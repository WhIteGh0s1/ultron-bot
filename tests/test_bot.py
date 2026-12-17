"""Автотесты Альтрона без настоящего Telegram: фейковая сессия Bot API записывает все вызовы,
модель подменена сценариями. Запуск:  .venv\\Scripts\\python -X utf8 tests\\test_bot.py"""
import asyncio
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback
from contextlib import contextmanager
from datetime import datetime
from functools import wraps
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="altron-test-"))
os.environ.update(BOT_TOKEN="123456:TEST", OWNER_IDS="1000001", ALLOWED_CHATS="", ACTIVE_CHANCE="0", COOLDOWN="0", CODE_MODEL="",
                  DATA_DIR=str(TMP), DB_PATH=str(TMP / "test.db"), MEMORY_REPO="", AUTO_UPDATE="0", LLM_API_KEY="test", RATE_N="100000", MENU_STYLE="richbuttons", STT_ENGINE="api")
sys.path.insert(0, str(ROOT))

from aiogram.client.session.base import BaseSession  # noqa: E402
from aiogram.exceptions import TelegramBadRequest  # noqa: E402
from aiogram.types import Chat, ChatMemberMember, InlineKeyboardButton, Message, MessageId, PhotoSize, Update, User  # noqa: E402
from aiogram.types import Poll  # noqa: E402
from lxml import html  # noqa: E402

import bot as B  # noqa: E402
import menu as M  # noqa: E402
import selfdev as SD  # noqa: E402
import vega_web as W  # noqa: E402

os.environ["MENU_STYLE"] = "richbuttons"  # тесты rich-меню; режим по умолчанию (photo) — в t_menu_photo_default
OWNER, GROUP = 1000001, -100500
BOT_USER = User(id=9235003238, is_bot=True, first_name="Альтрон", username="Ultron_bad_robot", can_read_all_group_messages=True)


def poll_data(pid, votes=(0, 0), total=0, anonymous=False, closed=False, question="Когда?", texts=("сб", "вс")):
    return dict(id=pid, question=question, options=[
        dict(text=t, voter_count=n, persistent_id=str(i)) for i, (t, n) in enumerate(zip(texts, votes))],
        total_voter_count=total, is_closed=closed, is_anonymous=anonymous, type="regular",
        allows_multiple_answers=True, allows_revoting=True, members_only=False)


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls, self.mid = [], 5000
        self.bad_requests = {}

    async def close(self):
        pass

    async def stream_content(self, *a, **k):
        yield b""

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        name = type(method).__name__
        if name in self.bad_requests:
            raise TelegramBadRequest(method=method, message=self.bad_requests.pop(name))
        if name == "GetMe":
            return BOT_USER
        if name == "GetChatMember":
            return ChatMemberMember(user=User(id=method.user_id, is_bot=False, first_name="x"), status="member")
        if name == "CopyMessage":
            self.mid += 1
            return MessageId(message_id=self.mid)
        if name == "StopPoll":
            return Poll(**poll_data(str(method.message_id), (2, 1), 3, closed=True))
        if name.startswith("Send") and name != "SendChatAction" or name == "ForwardMessage":
            self.mid += 1
            extra = {}
            if name == "SendPhoto":
                extra["photo"] = [PhotoSize(file_id="BANNER_FID", file_unique_id="b", width=1280, height=720)]
            if name == "SendPoll":
                texts = [getattr(o, "text", o) for o in method.options]
                extra["poll"] = poll_data(str(self.mid), [0] * len(texts), anonymous=method.is_anonymous,
                                          question=method.question, texts=texts)
            return Message(message_id=self.mid, date=datetime.now(), from_user=BOT_USER,
                           chat=Chat(id=method.chat_id, type="private" if method.chat_id > 0 else "supergroup", title="ИСП-21"),
                           text=getattr(method, "text", None), caption=getattr(method, "caption", None), **extra)
        return True

    def of(self, name):
        return [c for c in self.calls if type(c).__name__ == name]


S = FakeSession()
B.bot.session = S
B.ME.update(id=BOT_USER.id, username=BOT_USER.username)
SCRIPT: list[list[dict]] = []   # что «модель» ответит на следующие вызовы
PROMPTS: list[str] = []


MODELS: list = []


async def fake_think(prompt, model=None):
    PROMPTS.append(prompt)
    MODELS.append(model)
    return SCRIPT.pop(0) if SCRIPT else [{"type": "ignore"}]

real_think = B.think
B.think = fake_think
B.set_setting(0, "quiet", {"off": True})  # тесты не зависят от времени суток


class FakeLLM:  # для зрения
    class chat:
        class completions:
            @staticmethod
            async def create(**kw):
                class R:
                    choices = [type("C", (), {"message": type("M", (), {"content": "расписание: 1. базы данных 2. физра"})})]
                return R()

B.llm = FakeLLM()


def make_docx_bytes() -> bytes:
    from docx import Document
    d = Document()
    d.add_paragraph("Лабораторная работа 3. Базы данных")
    d.add_paragraph("Срок сдачи: 28 ноября")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


async def fake_download(file_id):
    S.calls.append(type("Download", (), {"file_id": file_id})())
    if file_id.startswith("DOC"):
        return io.BytesIO(make_docx_bytes())
    return io.BytesIO(b"\xff\xd8\xff fake jpeg")

B.bot.download = fake_download

UID = {"v": 1}


def upd(**payload):
    UID["v"] += 1
    return Update.model_validate({"update_id": UID["v"], **payload}, context={"bot": B.bot})


def msg(text=None, user=11, name="Дима", chat=GROUP, reply_to=None, photo=False, mid=None):
    UID["v"] += 1
    m = {"message_id": mid or UID["v"], "date": int(time.time()),
         "chat": {"id": chat, "type": "private" if chat > 0 else "supergroup", "title": None if chat > 0 else "ИСП-21"},
         "from": {"id": user, "is_bot": False, "first_name": name}}
    if text is not None:
        m["caption" if photo else "text"] = text
    if photo:
        m["photo"] = [{"file_id": "PHOTO1", "file_unique_id": "p1", "width": 800, "height": 600}]
    if reply_to:
        m["reply_to_message"] = reply_to
    return m


async def feed(**payload):
    await B.dp.feed_update(B.bot, upd(**payload))


def isolated_db(test):
    # Дополнительные чаты и глобальные настройки не должны влиять на остальные сценарии.
    @wraps(test)
    async def run():
        db = sqlite3.connect(":memory:")
        try:
            B.db.backup(db)
            with patch.object(B, "db", db):
                await test()
        finally:
            db.close()
    return run


def cb(data, user=OWNER, mid=None):
    return {"id": str(UID["v"]), "from": {"id": user, "is_bot": False, "first_name": "Староста"}, "chat_instance": "x",
            "data": data, "message": {"message_id": mid or S.mid, "date": int(time.time()), "chat": {"id": user, "type": "private"}}}


# ---------------- тесты ----------------
async def t_private_stranger():
    await feed(message=msg("привет", user=1, chat=1))
    assert "только для своей группы" in S.of("SendMessage")[-1].text


async def t_silent_save():
    n = len(PROMPTS)
    await feed(message=msg("всем привет, кто на парах", user=12, name="Катя"))
    assert len(PROMPTS) == n, "без обращения модель не должна вызываться"
    assert B.db.execute("SELECT count(*) FROM messages WHERE text LIKE '%кто на парах%'").fetchone()[0] == 1


async def t_reply():
    SCRIPT.append([{"type": "reply", "text": "Ну привет."}])
    m = msg("вега привет")
    await feed(message=m)
    sent = S.of("SendMessage")[-1]
    assert sent.reply_parameters.message_id == m["message_id"]
    assert sent.text == "Ну привет", sent.text  # без точки в конце
    assert MODELS[-1] is None, "болтовня — быстрая модель"


async def t_poll():
    SCRIPT.append([{"type": "poll", "question": "Когда шашлыки?", "options": ["сб", "вс"]}])
    await feed(message=msg("вега сделай опрос"))
    p = S.of("SendPoll")[-1]
    assert p.question == "Когда шашлыки?" and [o.text if hasattr(o, "text") else o for o in p.options] == ["сб", "вс"]
    assert "[опрос: Когда шашлыки? — сб: 0, вс: 0 (всего 0)]" in B.history(GROUP, BOT_USER.id)[0]


@isolated_db
async def t_poll_updates():
    assert {"poll", "poll_answer"} <= set(B.dp.resolve_used_update_types())
    assert {"polls", "poll_votes"} <= set(B.STATE_TABLES)
    cid = -100701
    original = dict(msg(chat=cid), poll=poll_data("live"))
    await feed(message=original)
    voter = dict(id=760, is_bot=False, first_name="Лена")

    async def vote(ids):
        await feed(poll_answer=dict(poll_id="live", user=voter, option_ids=ids,
                                    option_persistent_ids=list(map(str, ids))))

    await vote([0, 1])
    await feed(poll=poll_data("live", (1, 1), 1))
    hist = B.history(cid, BOT_USER.id)[0]
    assert "[опрос: Когда? — сб: 1, вс: 1 (всего 1)]" in hist and hist.count("Лена") == 2
    await feed(poll=poll_data("live", (0, 1), 1))
    await vote([1])
    await vote([1])
    await feed(message=msg("вега кто ответил?", chat=cid, reply_to=original))
    assert "вс — Лена" in PROMPTS[-1] and "сб — Лена" not in PROMPTS[-1]
    assert "вс: 1 (всего 1)" in PROMPTS[-1].split("Ответ на #")[-1]
    await vote([])
    await feed(poll=poll_data("live", closed=True))
    assert not B.db.execute("SELECT 1 FROM poll_votes WHERE poll_id='live'").fetchone()
    hist = B.history(cid, BOT_USER.id)[0]
    assert "Лена" not in hist and "(всего 0)] [закрыт]" in hist and hist.count("[опрос:") == 1


@isolated_db
async def t_poll_recovery():
    cid = -100705
    old = msg(chat=cid)
    B.save(upd(message=old).message, "[опрос: Когда? | сб / вс]")
    old["poll"] = poll_data("legacy", (2, 0), 2)
    SCRIPT.append([dict(type="poll_results")])
    await feed(message=msg("вега покажи голоса", chat=cid, reply_to=old))
    assert "сб: 2, вс: 0" in S.of("SendMessage")[-1].text
    await feed(poll=poll_data("legacy", (3, 0), 3, closed=True))
    await feed(poll=poll_data("legacy", (1, 0), 1))
    await feed(message=old)
    row = B.db.execute("SELECT text FROM messages WHERE chat_id=? AND msg_id=?", (cid, old["message_id"])).fetchone()
    assert "сб: 3, вс: 0 (всего 3)] [закрыт]" in row[0]


@isolated_db
async def t_poll_anonymous_snapshot():
    cid = -100702
    await feed(message=dict(msg(chat=cid), poll=poll_data("anon", (2, 3), 5, anonymous=True)))
    await feed(poll_answer=dict(poll_id="anon", user=dict(id=761, is_bot=False, first_name="Никита"),
                                option_ids=[1], option_persistent_ids=["1"]))
    assert not B.db.execute("SELECT 1 FROM poll_votes WHERE poll_id='anon'").fetchone()
    SCRIPT.append([{"type": "poll_results"}])
    await feed(message=msg("вега итоги", chat=cid))
    summary = S.of("SendMessage")[-1].text
    assert "вс: 3 (всего 5)" in summary and "момент отправки" in summary and "Никита" not in summary
    SCRIPT.append([{"type": "poll_results"}])
    await feed(message=msg("вега итоги", chat=-100703))
    assert "не нашла" in S.of("SendMessage")[-1].text


@isolated_db
async def t_poll_stop_owner_only():
    cid = -100704
    SCRIPT.append([dict(type="poll", question="Когда?", options=["сб", "вс"])])
    await feed(message=msg("вега опрос", chat=cid))
    mid = S.mid
    other = dict(msg(chat=cid), poll=poll_data("other"))
    await feed(message=other)
    with patch.object(B, "is_admin", AsyncMock(return_value=True)):
        for uid, target in ((11, mid), (OWNER, other["message_id"]), (OWNER, mid)):
            SCRIPT.append([dict(type="stop_poll", message_id=target)])
            await feed(message=msg("вега закрой", chat=cid, user=uid))
    assert [(p.chat_id, p.message_id) for p in S.of("StopPoll")] == [(cid, mid)]
    assert "(всего 3)] [закрыт]" in S.of("SendMessage")[-1].text
    assert B.db.execute("SELECT closed,total FROM polls WHERE poll_id=?", (str(mid),)).fetchone() == (1, 3)


async def t_admin_only():
    SCRIPT.append([{"type": "pin", "message_id": 5}])
    await feed(message=msg("вега закрепи", user=13, name="Саня"))
    assert "админам" in S.of("SendMessage")[-1].text and not S.of("PinChatMessage")
    SCRIPT.append([{"type": "pin", "message_id": 5}])
    await feed(message=msg("вега закрепи", user=OWNER, name="Староста"))
    assert S.of("PinChatMessage"), "владельцу закреп разрешён"


async def t_rule_from_chat():
    SCRIPT.append([{"type": "add_rule", "text": "если много пишут — пиши: пишите суть чуть тише"}, {"type": "reply", "text": "принял"}])
    await feed(message=msg("вега новое правило: если много пишут пиши пишите суть чуть тише", user=OWNER, name="Староста"))
    assert B.rules(GROUP), "правило должно сохраниться"


async def t_flood():
    now = int(time.time())
    for i in range(B.FLOOD_N):
        B.db.execute("INSERT INTO messages(chat_id,msg_id,user_id,name,text,date) VALUES(?,?,?,?,?,?)",
                     (GROUP, 90000 + i, 11, "Дима", "ахах", now))
    B.db.commit()
    B.last_flood.clear()
    SCRIPT.append([{"type": "send", "text": "пишите суть чуть тише"}])
    await feed(message=msg("лол", user=12, name="Катя"))
    assert "флуд" in PROMPTS[-1] and "пишите суть чуть тише" in PROMPTS[-1]
    assert S.of("SendMessage")[-1].text == "пишите суть чуть тише"
    B.db.execute("DELETE FROM messages WHERE msg_id>=90000")  # искусственные id не должны мешать следующим тестам
    B.db.commit()


async def t_photo_ignored_without_ask():
    n = len(S.of("Download"))
    await feed(message=msg("смотрите мем", photo=True, user=12, name="Катя"))
    assert len(S.of("Download")) == n, "без просьбы фото не смотрим"


async def t_photo_on_request():
    photo = msg(None, photo=True, user=12, name="Катя")
    await feed(message=photo)
    SCRIPT.append([{"type": "reply", "text": "первой парой базы"}])
    await feed(message=msg("вега глянь что на фото", reply_to=photo))
    assert S.of("Download"), "по просьбе фото смотрим"
    assert "[фото: расписание" in PROMPTS[-1]
    r = S.of("SetMessageReaction")[-1]
    assert r.reaction[0].emoji == "👀", "сначала глазки, потом ответ"


DOC_MSG: dict = {}


async def t_doc_ignored_without_ask():
    n = len(S.of("Download"))
    m = msg(None, user=12, name="Катя")
    m["caption"] = "вот методичка"
    m["document"] = {"file_id": "DOC1", "file_unique_id": "d1", "file_name": "лаба3.docx",
                     "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
    await feed(message=m)
    assert len(S.of("Download")) == n, "без просьбы документ не читаем"
    DOC_MSG.update(m)


async def t_doc_read_on_request():
    SCRIPT.append([{"type": "reply", "text": "сдать до 28 ноября"}])
    await feed(message=msg("вега прочитай когда сдавать", reply_to=DOC_MSG))
    assert "ДОКУМЕНТ «лаба3.docx»" in PROMPTS[-1] and "Срок сдачи: 28 ноября" in PROMPTS[-1], PROMPTS[-1][-300:]
    assert MODELS[-1] == B.SMART_MODEL, "файлы читает умная модель"
    # «что в том файле» без реплая — последний документ в чате, уже из кеша
    n = len(S.of("Download"))
    SCRIPT.append([{"type": "reply", "text": "там лаба"}])
    await feed(message=msg("вега что в том файле"))
    assert "Срок сдачи" in PROMPTS[-1] and len(S.of("Download")) == n, "второй раз из кеша"


async def t_document():
    SCRIPT.append([{"type": "document", "filename": "Отчёт куратору", "title": "Отчёт", "text": "Сдали:\n- Катя\nНе сдали:\n- Дима"}])
    await feed(message=msg("вега сделай отчёт в ворде", user=OWNER, name="Староста"))
    d = S.of("SendDocument")[-1]
    assert d.document.filename == "Отчёт куратору.docx" and len(d.document.data) > 3000


async def t_reminder():
    SCRIPT.append([{"type": "remind", "in_minutes": 0, "text": "первой парой базы"}])
    await feed(message=msg("вега напомни", user=OWNER, name="Староста"))
    try:
        await asyncio.wait_for(B.reminder_loop(), 1)
    except asyncio.TimeoutError:
        pass
    assert any((c.text or "").startswith("⏰ первой парой") for c in S.of("SendMessage"))


async def t_sticker_fallback():
    SCRIPT.append([{"type": "sticker", "emoji": "😂"}])
    await feed(message=msg("вега ахах"))
    assert S.of("SendMessage")[-1].text == "😂"  # своих стикеров нет — большой эмодзи


async def t_premium_emoji():
    B.CUSTOM_EMOJI.update({"🔥": "111", "✅": "222"})
    try:
        out = B.premium_emoji('красава 🔥 <b>сдал ✅</b> <tg-emoji emoji-id="9">🔥</tg-emoji>')
        assert out.count('emoji-id="111"') == 1 and 'emoji-id="222"' in out and 'emoji-id="9"' in out, out
        SCRIPT.append([{"type": "reply", "text": "огонь 🔥"}])
        await feed(message=msg("вега как я"))
        assert '<tg-emoji emoji-id="111">🔥</tg-emoji>' in S.of("SendMessage")[-1].text
    finally:
        B.CUSTOM_EMOJI.clear()


async def t_sticker_by_mood():
    B.db.executemany("INSERT OR REPLACE INTO stickers(uid,file_id,emoji,set_name,mood,descr) VALUES(?,?,?,?,?,?)",
                     [("u1", "ST_CRINGE", "🤩", "p", "кринж", "кот морщится"), ("u2", "ST_LOL", "🤩", "p", "смех", "ржущий мужик")])
    B.db.commit()
    SCRIPT.append([{"type": "sticker", "mood": "кринж", "about": "дима опять"}])
    await feed(message=msg("вега ну и кринж"))
    assert S.of("SendSticker")[-1].sticker == "ST_CRINGE"
    assert "кринж" in B.sticker_emojis()


async def t_no_tokens_on_noise():
    bot_msg = {"message_id": 4242, "date": int(time.time()), "chat": {"id": GROUP, "type": "supergroup", "title": "ИСП-21"},
               "from": {"id": BOT_USER.id, "is_bot": True, "first_name": "Альтрон"}, "text": "дима стабилен"}
    n = len(PROMPTS)
    for t in ("ахахах", "ок", "+", "))"):
        await feed(message=msg(t, reply_to=bot_msg))
    assert len(PROMPTS) == n, "на «ахах»/«ок» в ответ боту модель не зовём"
    SCRIPT.append([{"type": "reply", "text": "в 9"}])
    await feed(message=msg("а во сколько пара", reply_to=bot_msg))
    assert len(PROMPTS) == n + 1, "нормальный вопрос реплаем — отвечаем"


async def t_search_then_answer():
    async def fake_search(q):
        return "[ru] ЛАРП: ролевая игра живого действия"
    old = B.web_search
    B.web_search = fake_search
    try:
        SCRIPT.append([{"type": "search", "query": "ларп"}])
        SCRIPT.append([{"type": "reply", "text": "ларпер — тот кто отыгрывает роль"}])
        await feed(message=msg("вега кто такой ларпер"))
        assert "РЕЗУЛЬТАТЫ ПОИСКА" in PROMPTS[-1] and S.of("SendMessage")[-1].text.startswith("ларпер")
    finally:
        B.web_search = old


async def t_learn_slang():
    SCRIPT.append([{"type": "learn_slang", "term": "тюбик", "meaning": "тест-значение"}, {"type": "reply", "text": "запомнил"}])
    await feed(message=msg("вега тюбик это тест-значение, запомни"))
    assert any(x["term"] == "тюбик" for x in B.setting(0, "slang", []))


async def t_fun_actions():
    import fun

    async def fake_sound(q):
        return "это фиаско братан", b"OggS fake"

    async def fake_meme(t, texts):
        return "Drake Hotline Bling", b"\xff\xd8 fake"
    old = fun.sound, fun.meme
    fun.sound, fun.meme = fake_sound, fake_meme
    try:
        SCRIPT.append([{"type": "sound", "query": "фиаско"}, {"type": "meme", "template": "Drake", "texts": ["а", "б"]},
                       {"type": "dice", "emoji": "🎯"}])
        await feed(message=msg("вега ну и фиаско"))
        assert S.of("SendVoice") and S.of("SendPhoto") and S.of("SendDice")[-1].emoji == "🎯"
        assert B.db.execute("SELECT count(*) FROM messages WHERE text LIKE '[мемный звук%'").fetchone()[0]
    finally:
        fun.sound, fun.meme = old


async def t_reaction_pic():
    B.load_reactions()
    assert "битва говна и мочи" in B.reaction_list()
    SCRIPT.append([{"type": "pic", "name": "битва говна и мочи"}])
    await feed(message=msg("вега кинь битву говна и мочи"))
    ph = S.of("SendPhoto")[-1]
    assert ph.chat_id == GROUP
    assert B.db.execute("SELECT file_id FROM reactions WHERE name='битва говна и мочи'").fetchone()[0], "file_id кешируется"


async def t_argument_trigger():
    B.last_argue.clear()
    lines = [(11, "Дима", "ты чё несёшь, это бред"), (13, "Саня", "сам ты бред, тупой"), (11, "Дима", "заткнись лох"),
             (13, "Саня", "иди нах, клоун"), (11, "Дима", "ты неправ вообще"), (13, "Саня", "херню не неси")]
    n = len(PROMPTS)
    SCRIPT.append([{"type": "pic", "name": "битва говна и мочи"}])
    for uid, name, text in lines:
        await feed(message=msg(text, user=uid, name=name))
    assert len(PROMPTS) == n + 1 and "срутся" in PROMPTS[-1], PROMPTS[-1][-200:] if len(PROMPTS) > n else "нет вызова"
    assert S.of("SendPhoto"), "кинул картинку"


async def open_menu():
    await feed(message=msg("/menu", user=OWNER, chat=OWNER, name="Староста"))
    return S.mid


def menu_card(method, key):
    assert method.chat_id == OWNER and method.reply_markup is None
    rich = method.rich_message
    assert rich.skip_entity_detection and len(rich.media) == 1 and rich.media[0].id == key
    card = html.fragment_fromstring(rich.html, create_parent="div")
    img = card[0][0] if card[0].tag == "figure" else card[0]
    assert (img.tag, img.get("src")) in (("img", f"tg://photo?id={key}"), ("video", f"tg://video?id={key}")), (img.tag, img.get("src"))
    assert (img.tag == "video") == (type(rich.media[0].media).__name__ == "InputMediaAnimation")
    assert card[-1].tag == "tg-button-row" and card[-1].get("align") is None, "кнопки растянуты (без align)"
    return card


async def t_menu_open():
    n = len(S.of("SendPhoto"))
    await open_menu()
    card = menu_card(S.of("SendRichMessage")[-1], "home")
    assert len(S.of("SendPhoto")) == n and "Перекличка" in card.text_content()
    rows = card.findall("tg-button-row")
    keyboard = M.scr_home()[2].inline_keyboard
    assert len(rows) == len(keyboard)
    assert rows[0][0].text_content().endswith("Перекличка") and rows[-1][-1].text_content().endswith("Сохранить в GitHub")
    for row, expected in zip(rows, keyboard):
        assert row.get("align") is None and 1 <= len(row) == len(expected) <= 8
        for btn, src in zip(row, expected):
            assert btn.tag == "tg-button" and btn.get("type") == "callback_data"
            assert btn.get("data") == src.callback_data and btn.get("style") == src.style
            assert btn.text_content().endswith(src.text)
            if src.icon_custom_emoji_id:
                assert btn.find("tg-emoji").get("emoji-id") == src.icon_custom_emoji_id


async def t_menu_navigation():
    mid = await open_menu()
    for data in ("m:chat", "m:act", "m:ch:0.35", "m:mode", "m:rules", "m:notes", "m:rem", "m:persona", "m:people",
                 "m:person:11", "m:stats", "m:home"):
        n = len(S.of("EditMessageText"))
        await feed(callback_query=cb(data, mid=mid))
        assert len(S.of("EditMessageText")) == n + 1, data
        edit = S.of("EditMessageText")[-1]
        assert edit.message_id == mid == S.mid and edit.parse_mode is None
        act = data.split(":")[1]
        key = {"act": "chat", "ch": "chat", "mode": "chat", "person": "people"}.get(act, act)
        card = menu_card(edit, key)
        back = {"home": "m:roll", "person": "m:people"}.get(act, "m:home")
        assert card.find(f'.//tg-button[@data="{back}"]') is not None, data
    assert B.chance(GROUP) == 0.35 and B.setting(GROUP, "active") is False


async def t_menu_input():
    await open_menu()
    await feed(callback_query=cb("m:addnotes"))
    await feed(message=msg("лаба 3 по базам до пятницы", user=OWNER, chat=OWNER, name="Староста"))
    assert any("лаба 3" in t for _, t in B.notes(GROUP))
    await feed(callback_query=cb("m:setpersona"))
    await feed(message=msg("называй меня шеф", user=OWNER, chat=OWNER, name="Староста"))
    assert B.persona() == "называй меня шеф"


async def t_menu_stranger():
    await feed(callback_query=cb("m:home", user=13))
    assert S.of("AnswerCallbackQuery")[-1].text == "это меню старосты"


async def t_menu_stale():
    old = await open_menu()
    await open_menu()
    active = B.setting(GROUP, "active")
    await feed(callback_query=cb("m:act", mid=old))
    assert "/menu" in S.of("AnswerCallbackQuery")[-1].text
    assert B.setting(GROUP, "active") == active


async def t_menu_buttons():
    label, data = 'Чат <b> & "тест"', 'm:x:"&<>'
    link = InlineKeyboardButton(text=label, url="https://example.org/?a=1&b=2")
    k = M.kb([M.b(label, data, "danger"), link], [M.b(str(i), "я" * 32) for i in range(9)])
    rows = html.fragment_fromstring(M.rich_buttons(k), create_parent="div")
    assert [len(row) for row in rows] == [2, 8, 1]
    btn, url = rows[0]
    assert btn.text_content() == url.text_content() == label and btn.get("data") == data and btn.get("style") == "danger"
    assert url.get("type") == "url" and url.get("url") == link.url
    for invalid in ("", "я" * 33):
        try:
            M.rich_buttons(M.kb([M.b("Тест", invalid)]))
        except ValueError:
            continue
        raise AssertionError("пропущен некорректный размер callback_data")


async def t_menu_limits():
    k = M.kb([M.b("X", "m:home")])
    # Одна буква на кнопке, два блока заняты баннером и рядом кнопок.
    for body in ("<p>" + "&amp;" * 32767 + "</p>", "<p>x</p>" * 498):
        assert M.rich_card("chat", body, k, "richbuttons") is not None
        assert M.rich_card("chat", body + "<p>x</p>", k, "richbuttons") is None
    assert M.RICH["ok"]


async def t_menu_fallback():
    n = len(S.of("SendRichMessage"))
    with patch.dict(M.RICH), patch.dict(S.bad_requests, SendRichMessage='Bad Request: Unsupported start tag "tg-button-row"'):
        mid = await open_menu()
        photo = S.of("SendPhoto")[-1]
        assert not M.RICH["ok"] and photo.caption is None
        assert photo.reply_markup.inline_keyboard[0][0].callback_data == "m:roll"
        await feed(callback_query=cb("m:chat", mid=mid))
        edit = S.of("EditMessageMedia")[-1]
        assert edit.message_id == mid and edit.media.caption and edit.reply_markup
        await open_menu()
        assert len(S.of("SendRichMessage")) == n + 1 and S.of("SendPhoto")[-1] is not photo


async def t_menu_edit_fallback():
    mid = await open_menu()
    n = len(S.of("SendRichMessage"))
    with patch.dict(M.RICH), patch.dict(S.bad_requests, EditMessageText="Bad Request: buttons are not supported"):
        await feed(callback_query=cb("m:chat", mid=mid))
        assert not M.RICH["ok"] and len(S.of("SendRichMessage")) == n
        assert S.of("EditMessageMedia")[-1].message_id == mid == S.mid


async def t_menu_legacy_styles():
    with patch.dict(os.environ, MENU_STYLE="rich"):
        await open_menu()
        rich = S.of("SendRichMessage")[-1]
        assert rich.reply_markup and "<tg-button" not in rich.rich_message.html
    with patch.dict(os.environ, MENU_STYLE="photo"):
        n = len(S.of("SendPhoto"))
        await open_menu()
        assert len(S.of("SendPhoto")) == n + 1 and S.of("SendPhoto")[-1].reply_markup


async def t_allowed_chats():
    B.ALLOWED_CHATS.add(-1)
    try:
        await feed(message=msg("вега привет", chat=-999))
        assert S.of("LeaveChat")[-1].chat_id == -999
    finally:
        B.ALLOWED_CHATS.clear()


async def t_memory_roundtrip():
    repo = TMP / "memrepo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "t"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t"], check=True)
    B.MEM = repo
    B.export_memory()
    files = {p.relative_to(repo).as_posix() for p in repo.rglob("*") if ".git" not in p.parts and p.is_file()}
    assert {"people.json", "people.md", "notes.json", "chats.json"} <= files and any(f.endswith(".jsonl") for f in files), files
    assert subprocess.run(["git", "-C", str(repo), "log", "--oneline"], capture_output=True, text=True).stdout.strip()
    # на «новом сервере» с пустой базой история поднимается из репозитория
    import sqlite3
    old, total = B.db, B.db.execute("SELECT count(*) FROM messages").fetchone()[0]
    fresh = sqlite3.connect(":memory:")
    old.backup(fresh)
    for t in ("messages", *B.STATE_TABLES):
        fresh.execute(f"DELETE FROM {t}")
    B.db = fresh
    try:
        B.import_memory()
        assert fresh.execute("SELECT count(*) FROM messages").fetchone()[0] == total
        for t in ("rules", "notes", "settings", "people", "reminders", "members"):  # и всё состояние тоже
            a = old.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            assert a and fresh.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == a, t
    finally:
        B.db = old


async def t_roll_call():
    # двое из группы: Петя нажал Start, Вася — нет
    await feed(message=msg("всем ку", user=21, name="Петя"))
    await feed(message=msg("ку", user=22, name="Вася"))
    await feed(message=msg("/start", user=21, name="Петя", chat=21))
    assert "записал" in S.of("SendMessage")[-1].text
    SCRIPT.append([{"type": "roll_call"}])
    await feed(message=msg("вега спроси всех будут ли сегодня", user=OWNER, name="Староста"))
    asks = [c for c in S.of("SendRichMessage") if c.chat_id == 21]
    assert asks and asks[-1].protect_content
    card = asks[-1].rich_message
    assert card.media[0].id == "roll" and card.html.startswith('<figure><img src="tg://photo?id=roll"')
    assert card.html.count("<tg-button-row>") == 2 and card.html.endswith("</tg-button-row>")
    assert all(f'data="att:{key}:{B.today()}"' in card.html for key in B.ATT)
    assert all(label in card.html for label in ("Буду", "Онлайн", "Опоздаю", "Не буду"))
    assert "Вася" not in card.html and S.of("SendMessage")[-1].chat_id == OWNER
    report = S.of("SendMessage")[-1].text
    assert "спросила в личке: 1" in report and "Вася" in report and "start=go" in report, report
    # не староста перекличку не запустит
    SCRIPT.append([{"type": "roll_call"}])
    await feed(message=msg("вега спроси всех", user=22, name="Вася"))
    assert "только админам" in S.of("SendMessage")[-1].text


async def t_online_link():
    # Петя жмёт «онлайн» — ссылки ещё нет
    await feed(callback_query={**cb(f"att:online:{B.today()}", user=21), "message": {"message_id": 1, "date": int(time.time()),
               "chat": {"id": 21, "type": "private"}, "text": "📋 будешь сегодня на парах?"}})
    assert B.db.execute("SELECT status FROM attendance WHERE user_id=21").fetchone()[0] == "online"
    assert "пока нет" in [c for c in S.of("SendMessage") if c.chat_id == 21][-1].text
    # староста пересылает ссылку в личку — Петя её получает
    await feed(message=msg("Базы данных https://meet.jit.si/IsP21-bd", user=OWNER, name="Староста", chat=OWNER))
    got = [c for c in S.of("SendMessage") if c.chat_id == 21][-1].text
    assert "https://meet.jit.si/IsP21-bd" in got and "Базы данных" in got, got
    assert "разослал" in [c for c in S.of("SendMessage") if c.chat_id == OWNER][-1].text
    # все ответили — старосте сводка
    assert any("все ответили" in (c.text or "") for c in S.of("SendMessage") if c.chat_id == OWNER)


async def t_dm_chat():
    # своему в личке отвечает модель, ей видна ссылка; админ-действия отрезаны
    SCRIPT.append([{"type": "attendance", "status": "late", "note": "проспал"}, {"type": "reply", "text": "ок"},
                   {"type": "pin", "message_id": 1}])
    await feed(message=msg("я опоздаю минут на 20", user=21, name="Петя", chat=21))
    assert "ЛИЧКА" in PROMPTS[-1] and "meet.jit.si/IsP21-bd" in PROMPTS[-1]
    assert B.db.execute("SELECT status,note FROM attendance WHERE user_id=21").fetchone() == ("late", "проспал")
    assert not S.of("PinChatMessage") or S.of("PinChatMessage")[-1].chat_id != 21
    before = len(PROMPTS)
    await feed(message=msg("вега кто сегодня будет", user=OWNER, name="Староста"))
    assert len(PROMPTS) == before and S.of("SendMessage")[-1].chat_id == OWNER
    assert S.of("SendMessage")[-1].protect_content
    rep = S.of("SendMessage")[-1].text
    assert "опоздаю" in rep and "Петя" in rep, rep


async def t_absence_report():
    # Вася в чате без обращения: «я сегодня не приду, болею» — тихо отмечается
    SCRIPT.append([{"type": "attendance", "status": "no", "note": "болеет"}, {"type": "react", "emoji": "🫡"}])
    await feed(message=msg("я сегодня не приду болею", user=22, name="Вася"))
    assert MODELS[-1] == B.CHEAP_MODEL
    assert B.db.execute("SELECT status,note FROM attendance WHERE user_id=22").fetchone() == ("no", "болеет")
    SCRIPT.append([{"type": "set_fio", "user_id": 22, "fio": "Коновалов Андрей"}])
    await feed(message=msg("вега вася это Коновалов Андрей", user=OWNER, name="Староста"))
    # Даже со старой настройкой report_chat получатель — только личка.
    B.set_setting(0, "report_chat", -777)
    before = len(S.of("SendMessage"))
    await B.run(upd(message=msg("вега отчёты сюда", user=OWNER)).message, [{"type":"report_here"}], True)
    assert B.setting(0, "report_chat") == -777
    SCRIPT.append([{"type": "send_report"}])
    await feed(message=msg("вега отправь отчёт старостам", user=OWNER, name="Староста"))
    out = S.of("SendMessage")[before:]
    assert out and all(c.chat_id == OWNER and c.protect_content for c in out)
    rep = out[-1].text
    assert rep.startswith("РПО-25/1\nОтсутствующие за ") and "Коновалов Андрей - болеет" in rep, rep
    assert "Петя - опоздает" not in rep and "Петя - проспал" in rep, rep  # причина из лички
    assert "Дима - неизвестно" in rep, rep   # молчал


async def t_discord_lesson():
    import lessons as L
    from types import SimpleNamespace as NS
    # Костя (id 23) учится онлайн всегда
    await feed(message=msg("ку", user=23, name="Костя"))
    await feed(message=msg("/start", user=23, name="Костя", chat=23))
    SCRIPT.append([{"type": "always_online", "user_id": 23, "on": True}])
    await feed(message=msg("вега костя всегда онлайн", user=OWNER, name="Староста"))
    assert 23 in B.setting(0, "always_online")
    guild = NS(id=1)
    lesson_ch, other = NS(id=50, name="урок", guild=guild), NS(id=51, name="болталка", guild=guild)
    teacher = NS(id=7, display_name="Ирина Петровна", roles=[NS(name="Преподаватель")])
    student = NS(id=8, display_name="Саня", roles=[])
    st = lambda ch=None, stream=False: NS(channel=ch, self_stream=stream)
    L.CHANNEL = 50
    assert not L.started(student, st(), st(lesson_ch)), "ученик зашёл — не урок"
    assert not L.started(teacher, st(), st(other)), "препод в другом канале — не урок"
    assert L.started(teacher, st(lesson_ch), st(lesson_ch, True)), "включил демонстрацию — урок"
    L.last["t"] = 0
    await L.on_voice(teacher, st(), st(lesson_ch))
    got = [c for c in S.of("SendMessage") if c.chat_id == 23][-1].text
    assert "начал урок" in got and "discord.com/channels/1/50" in got, got
    n = len(S.of("SendMessage"))
    await L.on_voice(teacher, st(lesson_ch), st(lesson_ch, True))   # повтор в ту же пару — без спама
    assert len(S.of("SendMessage")) == n


async def t_duckduckgo():
    page = """<div class="result results_links">
        <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fa">Словарь</a>
        <a class="result__snippet">Точное <b>значение</b> слова</a></div>"""
    with patch.object(W, "download", return_value=(page.encode(), "text/html", "utf-8")) as get:
        result = await B.web_search("слово")
        get.assert_awaited_once_with("https://html.duckduckgo.com/html/", q="слово")
        assert "Словарь" in result and "Точное значение слова" in result and "https://example.org/a" in result


async def t_search_fallback():
    wiki = b'{"query":{"pages":[{"title":"Test","extract":"Definition","fullurl":"https://example.org"}]}}'
    with patch.object(W, "download", side_effect=[TimeoutError(), (b"{}", "", ""), (wiki, "", "")]) as get:
        result = await B.web_search("test")
        assert "[en] Test" in result and "Definition" in result
        assert "ru.wikipedia.org" in get.await_args_list[1].args[0]
    with patch.object(W, "download", side_effect=TimeoutError()):
        assert "не нашлось" in await B.web_search("нет связи")


async def t_news_rss():
    rss = """<rss><channel><item><title>Новый релиз &amp; обзор — Газета</title>
        <link>https://example.org/article</link><pubDate>Tue, 15 Dec 2026 10:00:00 GMT</pubDate>
        </item></channel></rss>"""
    with patch.object(W, "download", return_value=(rss.encode(), "application/rss+xml", "utf-8")) as get:
        result = await B.news_search("новый релиз")
        get.assert_awaited_once_with("https://news.google.com/rss/search", q="новый релиз", hl="ru", gl="RU", ceid="RU:ru")
        assert "Новый релиз & обзор" in result and "15 Dec" in result and "https://example.org/article" in result


async def t_fetch_page():
    page = "<style>мусор</style><p>Разбор <b>задачи</b></p><script>мусор</script>" + "я" * 9000
    with patch.object(W, "download", return_value=(page.encode(), "text/html", "utf-8")):
        text = await B.fetch_page("https://example.org/")
        assert text.startswith("Разбор задачи") and "мусор" not in text and len(text) == 8000
    with patch.object(W, "download", side_effect=TimeoutError()):
        assert "не удалось" in await B.fetch_page("https://example.org/")


async def t_fetch_limits():
    with patch.object(W.aiohttp.ClientSession, "get") as get:
        assert "не удалось" in await B.fetch_page("file:///example")
        get.assert_not_called()
        redirect = get.return_value.__aenter__.return_value
        redirect.status, redirect.headers = 302, {"Location": "file:///example"}
        assert "не удалось" in await B.fetch_page("https://example.org/")
        assert get.call_count == 1
    for ip in ("127.0.0.1", "10.0.0.1", "::1", "169.254.169.254"):
        try:
            W.public_socket((0, 0, 0, "", (ip, 80)))
        except OSError as e:
            assert "непубличный" in str(e)
        else:
            assert False, ip


async def t_three_steps():
    B.set_setting(GROUP, "mode", {"mode": "normal"})  # проверяем точный текст без случайных опечаток
    url = "https://example.org/read"
    SCRIPT.extend([[{"type": "search", "query": "термин"}, {"type": "reply", "text": "рано"}],
                   [{"type": "news", "query": "событие"}], [{"type": "fetch", "url": url}],
                   [{"type": "reply", "text": "готово"}]])
    n = len(S.of("SendMessage"))
    with patch.object(B, "web_search", return_value="нашёл термин") as search, \
            patch.object(B, "news_search", return_value="новость " + url) as news, \
            patch.object(B, "fetch_page", return_value="полный текст") as fetch:
        await feed(message=msg("вега проверь событие"))
        search.assert_awaited_once_with("термин")
        news.assert_awaited_once_with("событие")
        fetch.assert_awaited_once_with(url)
    assert all(x in PROMPTS[-1] for x in ("нашёл термин", "новость " + url, "полный текст", "Лимит шагов"))
    assert [s.text for s in S.of("SendMessage")[n:]] == ["готово"]


async def t_direct_link():
    n = len(PROMPTS)
    m = msg("вега перескажи https://example.org/article?lang=ru")
    SCRIPT.append([{"type": "reply", "text": "прочитал"}])
    with patch.object(B, "fetch_page", return_value="статья с сайта") as fetch:
        await feed(message=m)
        fetch.assert_awaited_once_with("https://example.org/article?lang=ru")
    assert len(PROMPTS) == n + 1 and "статья с сайта" in PROMPTS[-1]


async def t_tool_limit():
    B.set_setting(GROUP, "mode", {"mode": "normal"})  # в режиме копирования бывают нарочные опечатки
    SCRIPT.extend([[{"type": "search", "query": q}] for q in ("a", "a", "b", "c")])
    n = len(PROMPTS)
    with patch.object(B, "web_search", side_effect=TimeoutError()) as search:
        await feed(message=msg("вега уточни значение"))
        assert [c.args[0] for c in search.await_args_list] == ["a", "b"]
    assert len(PROMPTS) == n + 4 and "не удалось проверить" in S.of("SendMessage")[-1].text, (len(PROMPTS) - n, S.of("SendMessage")[-1].text)


async def t_passive_no_tools():
    m = upd(message=msg("как интересно", photo=True)).message
    SCRIPT.append([{"type": "search", "query": "слово"}, {"type": "news", "query": "слово"},
                   {"type": "fetch", "url": "https://example.org"}, {"type": "inspect", "message_id": m.message_id}])
    with patch.object(W, "download") as get, patch.object(B.bot, "download") as download:
        acts, _ = await B.decide(m, "active", False)
        assert not acts
        get.assert_not_awaited()
        download.assert_not_awaited()


async def t_reply_forward():
    old = msg("Заголовок из канала", mid=801)
    old["forward_origin"] = {"type": "hidden_user", "sender_user_name": "Автор", "date": int(time.time())}
    old["entities"] = [{"type": "text_link", "offset": 0, "length": 9, "url": "https://example.org/news"}]
    SCRIPT.append([{"type": "reply", "text": "вижу"}])
    await feed(message=msg("вега это правда?", reply_to=old))
    assert all(x in PROMPTS[-1] for x in ("Ответ на #801", "[переслано]", "Автор", "Заголовок из канала", "example.org/news"))


async def t_context_media():
    for attachment, question, expected in (
            (msg(photo=True), "какая у нас вторая пара?", "[фото: расписание"),
            ({**msg(), "document": {"file_id": "DOC2", "file_unique_id": "d2", "file_name": "задание.docx"}},
             "до какого числа сдавать?", "Срок сдачи: 28 ноября")):
        await feed(message=attachment)
        mid = attachment["message_id"]
        SCRIPT.extend([[{"type": "inspect", "message_id": mid}], [{"type": "reply", "text": "нашёл"}]])
        await feed(message=msg("вега " + question))
        assert f"Недавние вложения для inspect: #{mid}" in PROMPTS[-2]
        assert expected in PROMPTS[-1].split("ВЛОЖЕНИЕ")[-1] and MODELS[-1] == B.SMART_MODEL


async def t_inspect_other_chat():
    photo = msg(photo=True, chat=-900)
    await feed(message=photo)
    SCRIPT.extend([[{"type": "inspect", "message_id": photo["message_id"]}], [{"type": "reply", "text": "нет фото"}]])
    with patch.object(B.bot, "download") as download:
        await feed(message=msg("вега что здесь?", chat=-901))
        download.assert_not_awaited()
    assert "Вложение недоступно" in PROMPTS[-1]


def speech_message(kind, **kwargs):
    media = {"file_id": kind, "file_unique_id": kind, "duration": 3}
    if kind == "video_note":
        media["length"] = 240
    return {**msg(**kwargs), kind: media}


async def t_voice_and_video_note():
    voice, video = speech_message("voice"), speech_message("video_note", user=OWNER, chat=OWNER)
    transcribe = AsyncMock(side_effect=[SimpleNamespace(text="Вега, ты тут?"), SimpleNamespace(text="про кружок")])
    with patch.object(B.llm, "audio", SimpleNamespace(transcriptions=SimpleNamespace(create=transcribe)), create=True), \
            patch.object(B, "audio_mp3", return_value=b"mp3") as convert, patch.object(B, "STT_MODEL", "test-stt"):
        for m, speech in ((voice, "Вега, ты тут?"), (video, "про кружок")):
            SCRIPT.append([{"type": "reply", "text": "слышу"}])
            await feed(message=m)
            hist, _ = B.history(m["chat"]["id"], BOT_USER.id)
            assert f"[голосовое: {speech}]" in hist and f"[голосовое: {speech}]" in PROMPTS[-1]
            assert S.of("SendMessage")[-1].text == "слышу"
        assert [c.args[1] for c in convert.call_args_list] == [".ogg", ".mp4"]
        transcribe.assert_awaited_with(model="test-stt", file=("speech.mp3", b"mp3"))
        SCRIPT.append([{"type": "reply", "text": "уже слышал"}])
        await feed(message=msg("вега что он сказал?", reply_to=voice))
        assert transcribe.await_count == 2 and "Вега, ты тут?" in PROMPTS[-1].split("Ответ на #")[-1]


async def t_voice_failure():
    m = speech_message("voice", chat=-800)
    transcribe = AsyncMock(side_effect=TimeoutError())
    with patch.object(B.llm, "audio", SimpleNamespace(transcriptions=SimpleNamespace(create=transcribe)), create=True), \
            patch.object(B, "audio_mp3", side_effect=FileNotFoundError()):
        await feed(message=m)
        transcribe.assert_awaited_once()
        assert "[голосовое]" in B.history(-800, BOT_USER.id)[0]


async def t_ffmpeg():
    paths = []

    def fake_run(args, **kw):
        src = Path(args[args.index("-i") + 1])
        paths.append(src)
        assert src.read_bytes() == b"video" and src.suffix == ".mp4"
        assert args[0] == "ffmpeg" and "-vn" in args and args[-3:] == ["-f", "mp3", "pipe:1"]
        assert kw["check"] and kw["timeout"] > 0
        return SimpleNamespace(stdout=b"audio")

    with patch.object(B.subprocess, "run", side_effect=fake_run):
        assert B.audio_mp3(b"video", ".mp4") == b"audio"
    assert not paths[0].exists()
    with patch.object(B.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "ffmpeg")):
        m = upd(message=speech_message("video_note")).message
        assert B.describe(await B.with_speech(m)) == "[кружок]"


async def t_old_name():
    n = len(PROMPTS)
    await feed(message=msg("альтрон ты тут?"))
    assert len(PROMPTS) == n and "Вега" in S.of("SendMessage")[-1].text
    SCRIPT.append([{"type": "reply", "text": "тут"}])
    await feed(message=msg("вега ты тут?"))
    assert len(PROMPTS) == n + 1


async def t_self_quote():
    await feed(message=msg("ну я же долбоеб, буду ко второй паре 100%", user=31, name="Админ"))
    facts = B.db.execute("SELECT facts FROM people WHERE user_id=31").fetchone()[0]
    assert "сам писал" in facts and "ко второй паре 100%" in facts, facts
    SCRIPT.append([{"type": "reply", "text": "ну да"}])
    await feed(message=msg("вега я сегодня рано", user=31, name="Админ"))
    assert "ко второй паре 100%" in PROMPTS[-1]


async def t_no_mat():
    SCRIPT.append([{"type": "reply", "text": "это пиздец, блять, полная хуйня"}])
    await feed(message=msg("вега скажи честно"))
    out = S.of("SendMessage")[-1].text.lower()
    assert not any(w in out for w in ("пизд", "бля", "хуй")), out
    assert "Помощница" not in B.SYSTEM or True and "женском роде" in B.SYSTEM


async def t_starosta_chat():
    B.set_setting(0, "report_chat", -777)
    B.set_setting(0, "home_chat", GROUP)
    real = B.bot.get_chat_member
    async def admin_member(chat_id, user_id):
        from types import SimpleNamespace
        return SimpleNamespace(status="administrator")
    B.bot.get_chat_member = admin_member
    try:
        n = len(PROMPTS)
        await feed(message=msg("Внимание! Новое расписание на неделю", user=41, name="Завуч", chat=-777))
        copies = [c for c in S.of("CopyMessage") if c.chat_id == GROUP and c.from_chat_id == -777]
        assert copies, "объявление админа должно уйти в группу"
        assert "из чата старост" in [c for c in S.of("SendMessage") if c.chat_id == GROUP][-1].text
        assert len(PROMPTS) == n, "без обращения в чате старост не болтаем"
    finally:
        B.bot.get_chat_member = real
    # обычный участник того чата — не пересылаем
    before = len(S.of("CopyMessage"))
    await feed(message=msg("Внимание всем привет", user=42, name="Староста ИСП", chat=-777))
    assert len(S.of("CopyMessage")) == before
    # спросили Вегу — не знает, передаёт старосте
    SCRIPT.append([{"type": "reply", "text": "Я про это не знаю, могу передать старосте группы"},
                   {"type": "ask_owner", "text": "когда сдают журналы?"}, {"type": "pin", "message_id": 1}])
    await feed(message=msg("вега когда ваша группа сдаёт журналы?", user=42, name="Староста ИСП", chat=-777))
    assert "ЧАТ СТАРОСТ" in B.SYSTEM
    assert any("когда сдают журналы" in (c.text or "") for c in S.of("SendMessage") if c.chat_id == OWNER)
    assert not S.of("PinChatMessage") or S.of("PinChatMessage")[-1].chat_id != -777
    B.set_setting(0, "home_chat", None)


async def t_xlsx_pdf():
    SCRIPT.append([{"type": "document", "filename": "Посещаемость.xlsx", "title": "Посещаемость",
                    "text": "ФИО | 15.12 | 16.12\nКоновалов Андрей | н | +\nАлиев Эмин | + | +"}])
    await feed(message=msg("вега сделай таблицу посещаемости", user=OWNER, name="Староста"))
    d = S.of("SendDocument")[-1]
    assert d.document.filename == "Посещаемость.xlsx"
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(d.document.data)).active
    assert ws["A2"].value == "Коновалов Андрей" and ws["B2"].value == "н" and ws["A1"].font.bold
    SCRIPT.append([{"type": "document", "filename": "Заявление.pdf", "title": "Заявление", "text": "Прошу отпустить\n- пункт"}])
    await feed(message=msg("вега сделай заявление в пдф", user=OWNER, name="Староста"))
    d = S.of("SendDocument")[-1]
    assert d.document.filename == "Заявление.pdf" and d.document.data[:4] == b"%PDF"


async def t_quiet_mode():
    from unittest.mock import patch as P
    with P.object(B, "quiet_now", return_value=True):
        B.set_setting(GROUP, "active", True)
        old = B.ACTIVE_CHANCE
        B.chance = lambda c: 1.0
        n = len(PROMPTS)
        await feed(message=msg("интересно что там у всех с курсовыми происходит", user=12, name="Катя"))
        assert len(PROMPTS) == n, "в тишину сама не влезает"
        SCRIPT.append([{"type": "reply", "text": "тут"}])
        await feed(message=msg("вега ты тут", user=12, name="Катя"))
        assert len(PROMPTS) == n + 1, "на обращение отвечает"
        B.chance = lambda c: old
    SCRIPT.append([{"type": "quiet", "off": True}])
    await feed(message=msg("вега выключи тишину", user=OWNER, name="Староста"))
    assert B.setting(0, "quiet") == {"off": True} and not B.quiet_now()
    SCRIPT.append([{"type": "quiet", "off": True}])
    await feed(message=msg("вега выключи тишину", user=12, name="Катя"))
    assert "только админам" in S.of("SendMessage")[-1].text


async def t_rate_limit():
    old_n, B.RATE_N = B.RATE_N, 5
    B.rate_log.clear()
    B.rate_warned.clear()
    n = len(PROMPTS)
    for i in range(B.RATE_N + 3):
        SCRIPT.append([{"type": "reply", "text": "ну"}])
        await feed(message=msg(f"вега вопрос {i}", user=51, name="Спамер"))
    assert len(PROMPTS) == n + B.RATE_N, len(PROMPTS) - n
    assert "притормози" in S.of("SendMessage")[-1].text
    SCRIPT.clear()
    B.RATE_N = old_n


async def t_no_copy_for_users():
    SCRIPT.append([{"type": "copy", "message_id": 5}])
    before = len(S.of("CopyMessage"))
    await feed(message=msg("вега скопируй это 100 раз", user=52, name="Тролль"))
    assert len(S.of("CopyMessage")) == before


async def t_tag_all():
    SCRIPT.append([{"type": "tag_all", "text": "завтра пары отменили"}])
    await feed(message=msg("вега отметь всех", user=OWNER, name="Староста"))
    txt = S.of("SendMessage")[-1].text
    assert "завтра пары отменили" in txt and 'tg://user?id=22' in txt, txt
    SCRIPT.append([{"type": "tag_all", "text": "спам"}])
    await feed(message=msg("вега отметь всех", user=22, name="Вася"))
    assert "только админам" in S.of("SendMessage")[-1].text


async def t_routing():
    SCRIPT.append([{"type": "reply", "text": "норм"}])
    await feed(message=msg("вега как настроение", user=61, name="Лёша"))
    assert MODELS[-1] is None, "болтовня — основная модель"
    SCRIPT.append([{"type": "reply", "text": "держи"}])
    await feed(message=msg("вега составь объяснительную что я опоздал из-за автобуса", user=61, name="Лёша"))
    assert MODELS[-1] == B.SMART_MODEL == "claude-fable-5-2"
    SCRIPT.append([{"type": "reply", "text": "42"}])
    await feed(message=msg("вега сколько будет 17*23", user=61, name="Лёша"))
    assert MODELS[-1] == B.SMART_MODEL


async def t_hello_once():
    B.HELLO_PAUSE = 0
    B.set_setting(0, "home_chat", GROUP)
    await asyncio.wait_for(B.hello_once(), 10)
    hello = [c for c in S.of("SendMessage") if c.chat_id == GROUP][-1].text
    assert "меня зовут Вега" in hello and "start=go" in hello
    assert S.of("SetChatTitle")[-1].title == "Collisium"
    assert B.group_chats()[GROUP] == "Collisium"
    n = len(S.of("SendMessage"))
    await asyncio.wait_for(B.hello_once(), 5)   # второй раз не здоровается
    assert len(S.of("SendMessage")) == n
    B.set_setting(0, "home_chat", None)


async def t_commands():
    await B.set_commands()
    names = [c.command for x in S.of("SetMyCommands") for c in x.commands]
    assert "roll" in names and "link" in names
    n = len(PROMPTS)
    await feed(message=msg("/who", user=12, name="Катя"))
    assert len(PROMPTS) == n, "команды без модели"
    await feed(message=msg("/roll", user=12, name="Катя"))   # не староста — ничего
    await feed(message=msg("/roll", user=OWNER, name="Староста"))
    assert "спросила в личке" in S.of("SendMessage")[-1].text
    await feed(message=msg("/tagall пары отменили", user=OWNER, name="Староста"))
    assert "пары отменили" in S.of("SendMessage")[-1].text and "tg://user" in S.of("SendMessage")[-1].text


async def t_menu_photo_default():
    old = os.environ.get("MENU_STYLE", "richbuttons")
    os.environ["MENU_STYLE"] = "photo"
    try:
        M.ACTIVE.clear()
        await feed(message=msg("/menu", user=OWNER, chat=OWNER, name="Староста"))
        r = S.of("SendPhoto")[-1]
        texts = [x.text for row in r.reply_markup.inline_keyboard for x in row]
        assert r.caption is None and texts[0] == "Перекличка" and "Отчёт старостам" not in texts, texts
        assert all(t[0].isalnum() for t in texts)
    finally:
        os.environ["MENU_STYLE"] = old


async def t_menu_anim_fallback():
    from aiogram.exceptions import TelegramBadRequest as TBR
    if not (M.BANNERS / "home.mp4").exists():  # живые баннеры выключены по умолчанию и не лежат в репозитории
        return
    M.RICH["ok"], M.ANIM["ok"] = True, True
    real = S.make_request
    calls = {"n": 0}
    async def reject_video(bot, method, timeout=None):
        if type(method).__name__ == "SendRichMessage" and "tg://video" in method.rich_message.html and not calls["n"]:
            calls["n"] += 1
            raise TBR(method=method, message="Bad Request: VIDEO_CONTENT_TYPE_INVALID")
        return await real(bot, method, timeout)
    S.make_request = reject_video
    try:
        await feed(message=msg("/menu", user=OWNER, chat=OWNER, name="Староста"))
        last = S.of("SendRichMessage")[-1].rich_message.html
        assert not M.ANIM["ok"] and "tg://photo?id=home" in last, last[:80]
    finally:
        S.make_request = real
        M.ANIM["ok"] = True


async def t_ask_who():
    B.set_setting(0, "who_asked", None)
    await feed(message=msg("/roll", user=OWNER, name="Староста"))
    asks = [c for c in S.of("SendMessage") if c.chat_id == OWNER and "кто это?" in (c.text or "")]
    assert asks, "после переклички спрашивает старосту, кто есть кто"
    n = len(asks)
    await feed(message=msg("/roll", user=OWNER, name="Староста"))
    assert len([c for c in S.of("SendMessage") if c.chat_id == OWNER and "кто это?" in (c.text or "")]) == n, "раз в день"
    SCRIPT.append([{"type": "set_fio", "user_id": 21, "fio": "Петров Пётр"}, {"type": "reply", "text": "записала"}])
    await feed(message=msg("1 — Петров Пётр", user=OWNER, chat=OWNER, name="Староста"))
    assert "Люди без ФИО" in PROMPTS[-1]
    assert B.setting(0, "fio")["21"] == "Петров Пётр"


async def t_discord_token_dm():
    import lessons as L
    from unittest.mock import AsyncMock, patch as P
    fake = ".".join(["MTIzNDU2Nzg5MDEyMzQ1Njc4OQ", "G" + "abcde", "x" * 38])  # выдуманный, по частям — чтобы не ловил сканер секретов
    with P.object(L, "restart", AsyncMock(return_value=True)):
        n = len(PROMPTS)
        await feed(message=msg(fake, user=OWNER, chat=OWNER, name="Староста"))
        assert len(PROMPTS) == n, "токен не уходит модели"
    assert B.secret_get("discord_token") == fake and fake not in str(B.setting(0, "secret:discord_token"))
    assert S.of("DeleteMessage"), "сообщение с токеном удалено"
    assert "client_id=123456789012345678" in S.of("SendMessage")[-1].text


SD_TASK = {"type": "self_improve", "task": "добавь приветствие"}
SD_REPO = "example/vega"
SD_SHA = "a" * 40
SD_BRANCH = "vega/self-20261216-130000-000123"


async def finish_sd():
    if SD.jobs:
        await asyncio.gather(*SD.jobs)


def completion(content):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


@isolated_db
async def t_models_from_chat():
    names = ["gpt-6.3-astra", "claude-fable-5-2", "gpt-6.2-sol"]
    catalog = AsyncMock(return_value=SimpleNamespace(data=[SimpleNamespace(id=n) for n in names]))
    action = dict(type="set_model", role="chat", model="GPT 6.3")
    with patch.object(B.llm, "models", SimpleNamespace(list=catalog), create=True), \
            patch.object(B, "models_cache", (0, [])), patch.object(B, "is_admin", AsyncMock(return_value=True)):
        SCRIPT.append([action])
        await feed(message=msg("вега смени модель", user=11))
        assert not catalog.called and not B.setting(0, "model:chat")
        await feed(message=msg("используй новый GPT 6.3", user=OWNER, chat=OWNER))
        assert B.model_for("chat") == names[0] and B.model_for("smart") == B.SMART_MODEL
        with patch.object(B.llm.chat.completions, "create", AsyncMock(return_value=completion('{"actions":[]}'))) as call:
            await real_think("привет")
            assert call.await_args.kwargs["model"] == names[0]
        await feed(message=msg("Вега, какие модели есть?", user=11))
        text = S.of("SendMessage")[-1].text
        assert all(name in text for name in names) and "чат — gpt-6.3-astra" in text
        assert catalog.await_count == 1
        expires, _ = B.models_cache
        assert 590 < expires - time.monotonic() <= 600
        B.models_cache = (0, names)
        SCRIPT.append([dict(action, role="all", model="claude-fabl-5-2")])
        await feed(message=msg("вега смени везде", user=OWNER))
        assert all(B.setting(0, "model:" + role) == names[1] for role in B.MODEL_ROLES)
        assert catalog.await_count == 2
        SCRIPT.append([dict(action, role="code", model="gpt-9.9-astra")])
        await feed(message=msg("вега смени для кода", user=OWNER))
        assert B.model_for("code") == names[1] and "Уточни" in S.of("SendMessage")[-1].text


@isolated_db
async def t_models_catalog_failure():
    catalog = AsyncMock(side_effect=RuntimeError("не показывать"))
    with patch.object(B.llm, "models", SimpleNamespace(list=catalog), create=True), patch.object(B, "models_cache", (0, [])):
        await feed(message=msg("какая сейчас модель?", user=OWNER, chat=OWNER))
        text = S.of("SendMessage")[-1].text
        assert B.LLM_MODEL in text and "Tooken" in text and "не показывать" not in text
        await B.model_action(dict(type="set_model", role="all", model="gpt 6.3"))
        assert not B.setting(0, "model:chat")


async def t_selfdev_code_retry():
    assert B.model_for("code") == "gpt-6.3-astra"
    messages = []
    data = {"edits": [dict(path="bot.py", old="x", new='print("}")')]}
    responses = [completion('{"edits": [{"path":"bot.py"}'), completion("готово\n```json\n" + json.dumps(data) + "\n```\nконец")]
    with patch.object(B.llm.chat.completions, "create", AsyncMock(side_effect=responses)) as call:
        assert await SD.ask(messages, "правки") == data
        first, retry = [c.kwargs for c in call.await_args_list]
        assert first["model"] == retry["model"] == "gpt-6.3-astra"
        assert first["max_tokens"] == 32000 and first["timeout"] == 600
        assert first["response_format"] == {"type": "json_object"}
        assert "верни только json" in retry["messages"][-1]["content"].lower()
        assert len(messages) == 2 and json.loads(messages[-1]["content"]) == data


async def t_selfdev_code_fallbacks():
    responses = [completion("не то"), completion("{"), RuntimeError("503"), completion('{"ok":true}')]
    with patch.object(B.llm.chat.completions, "create", AsyncMock(side_effect=responses)) as call:
        assert await SD.ask([], "код", uid=OWNER) == {"ok": True}
        assert [c.kwargs["model"] for c in call.await_args_list] == [
            "gpt-6.3-astra", "gpt-6.3-astra", "claude-fable-5-2", "claude-opus-5-5"]
        assert "claude-opus-5-5" in S.of("SendMessage")[-1].text


async def t_selfdev_code_format():
    responses = [RuntimeError("response_format unsupported"), completion('{"edits":[]}'),
                 completion('{"edits":[{"path":"bot.py","old":"a","new":"b"}]}')]
    with patch.object(B.llm.chat.completions, "create", AsyncMock(side_effect=responses)) as call, \
            patch.object(B, "model_for", return_value="custom-code"):
        data = await SD.ask([], "код", check=lambda d: SD.prepare_edits({"bot.py": "a\nc"}, d.get("edits")))
        assert data["edits"][0]["new"] == "b"
        assert ["response_format" in c.kwargs for c in call.await_args_list] == [True, False, False]
        assert all(c.kwargs["model"] == "custom-code" for c in call.await_args_list)


async def t_selfdev_code_failure():
    with patch.object(B.llm.chat.completions, "create", AsyncMock(return_value=completion("сломано"))) as call:
        try:
            await SD.ask([], "код")
            assert False
        except SD.DevError as exc:
            assert call.await_count == 6 and "JSON" not in str(exc) and "не отправляла" in str(exc)


async def t_selfdev_owner_only():
    with patch.object(SD, "propose", AsyncMock()) as propose, patch.object(B, "is_admin", AsyncMock(return_value=True)):
        for uid, chat in ((11, GROUP), (OWNER, GROUP), (OWNER, OWNER)):
            SCRIPT.append([SD_TASK])
            await feed(message=msg("вега научись здороваться", user=uid, chat=chat))
            await finish_sd()
        assert [(a.args[0].from_user.id, a.args[0].chat.id) for a in propose.await_args_list] == [
            (OWNER, GROUP), (OWNER, OWNER)]


async def t_selfdev_paths():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        for name in ("bot.py", "menu.py", "lessons.py", "vega_web.py", "fun.py", "tests/test_bot.py",
                     "assets/code.py", ".env", ".github/code.py", "tools/setup_bot.py", "tests/more/hidden.py"):
            path = work / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text("a = 1\nb = 1\n", encoding="utf-8")
        files = SD.sources(work)
        assert set(files) == {"bot.py", "menu.py", "lessons.py", "vega_web.py", "fun.py", "tests/test_bot.py"}
        valid = dict(path="tests/test_bot.py", old="a = 1", new="a = 2")
        for name in ("../bot.py", "tests/../bot.py", r"tests\..\bot.py", str(work / "bot.py"), ".github/code.py",
                     ".env", "assets/code.py", "tools/setup_bot.py", "tests/more/hidden.py", "tests/link.py"):
            try:
                SD.apply_edits(work, files, [valid, dict(valid, path=name)])
                assert False, name
            except SD.DevError:
                assert (work / valid["path"]).read_text(encoding="utf-8").startswith("a = 1")
        for old in ("", "1", "нет", files["bot.py"]):
            try:
                SD.apply_edits(work, files, [dict(valid, old=old)])
                assert False, old
            except SD.DevError:
                pass
        assert SD.apply_edits(work, files, [valid]) == {valid["path"]}


@contextmanager
def sd_scenario(codes):
    # Настоящие файлы только в одноразовой папке. Git, Docker, Tooken и GitHub заменены.
    commands, prompts = [], []
    responses = [{"read": [{"path": "bot.py", "start": 2, "end": 3}]}]
    for i in range(len(codes)):
        responses.append({"edits": [dict(path="bot.py", old=f"return {i}", new=f"return {i + 1}")],
                          "summary": f"Приветствие {i + 1}"})

    async def create(**kw):
        assert kw["model"] == B.model_for("code")
        prompts.append(kw["messages"][-1]["content"])
        message = SimpleNamespace(content=json.dumps(responses.pop(0), ensure_ascii=False))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    def fake_run(args, **kw):
        commands.append(args)
        if args[0] == "git":
            op = args[3]
            if args[3:5] == ["worktree", "add"]:
                work = Path(args[-2])
                work.mkdir()
                (work / "bot.py").write_text("# служебное\ndef hello():\n    return 0\n", encoding="utf-8")
            return subprocess.CompletedProcess(args, 0, {"diff": "2\t1\tbot.py", "rev-parse": SD_SHA}.get(op, ""))
        if args[:2] == ["docker", "run"]:
            code = codes.pop(0)
            if code == "timeout":
                raise subprocess.TimeoutExpired(args, kw["timeout"])
            return subprocess.CompletedProcess(args, code, "начало" + "x" * 7000 + "конец лога")
        return subprocess.CompletedProcess(args, 0, "")

    B.set_setting(0, "selfdev_usage", {})
    B.set_setting(0, "selfdev_pending", {})
    with patch.dict(os.environ, GITHUB_REPOSITORY=SD_REPO, GITHUB_TOKEN="FAKE_KEY"), \
            patch.object(SD.subprocess, "run", side_effect=fake_run), \
            patch.object(B.llm.chat.completions, "create", create), \
            patch.object(SD, "github", AsyncMock(return_value={"number": 17})) as api:
        yield commands, prompts, api


async def t_selfdev_failed_tests():
    with sd_scenario([1, "timeout", 1]) as (commands, prompts, api):
        SCRIPT.append([SD_TASK])
        await feed(message=msg("вега добавь себе приветствие", user=OWNER, chat=OWNER))
        await finish_sd()
        assert len(prompts) == 4 and "конец лога" in prompts[2] and "начало" not in prompts[2]
        assert "Превышено время" in prompts[3]
        assert len([a for a in commands if a[:2] == ["docker", "run"]]) == 3
        assert not any("push" in a or "commit" in a for a in commands) and not api.called
        assert any("remove" in a for a in commands) and "ветку не отправила" in S.of("SendMessage")[-1].text
        assert B.setting(0, "selfdev_usage")["count"] == 1


async def t_selfdev_proposal():
    with sd_scenario([1, 0]) as (commands, prompts, api):
        SCRIPT.append([SD_TASK])
        await feed(message=msg("вега научись здороваться", user=OWNER))
        await finish_sd()
        assert SD_TASK["task"] in prompts[0] and "2 hello" in prompts[0] and "return 0" not in prompts[0]
        assert "return 0" in prompts[1] and "служебное" not in prompts[1]
        assert commands[0][-1] == "refs/heads/main" and commands[1][-1] == "FETCH_HEAD"
        branch = commands[1][-3]
        assert SD.BRANCH.fullmatch(branch)
        runs = [a for a in commands if a[:2] == ["docker", "run"]]
        assert len(runs) == 2 and "--network=none" in runs[0] and "FAKE_KEY" not in str(commands)
        assert "python -X utf8 tests/test_bot.py" in runs[0][-1] and "--read-only" in runs[0]
        assert any("commit" in a and "user.name=Vega" in a for a in commands)
        assert [a[-1] for a in commands if "push" in a] == [f"HEAD:refs/heads/{branch}"]
        assert api.await_count == 1 and api.await_args.args == ("POST", "pulls")
        assert api.await_args.kwargs["base"] == "main" and api.await_args.kwargs["head"] == branch
        sent = S.of("SendMessage")[-1]
        assert sent.chat_id == OWNER and "Приветствие" in sent.text and "+2 / −1" in sent.text
        assert f"https://github.com/{SD_REPO}/pull/17" in sent.text
        assert [(b.text, b.callback_data) for b in sent.reply_markup.inline_keyboard[0]] == [
            ("Принять", "sd:ok:17"), ("Отклонить", "sd:no:17")]
        assert B.setting(0, "selfdev_pending")["17"]["sha"] == SD_SHA


@contextmanager
def sd_buttons(sha=SD_SHA, merged=True):
    with sd_scenario([]) as (_, _, api):
        B.set_setting(0, "selfdev_pending", {"17": dict(repo=SD_REPO, branch=SD_BRANCH, sha=SD_SHA,
                                                       owner=OWNER, message=900)})
        repo = {"full_name": SD_REPO}
        pr = dict(state="open", head=dict(repo=repo, ref=SD_BRANCH, sha=sha), base=dict(repo=repo, ref="main"))
        api.side_effect = [pr, {"merged": merged}, {}]
        with patch.object(B, "export_memory") as export, patch.object(B, "dispatch_next_run", return_value=True) as launch, \
                patch.object(B.dp, "stop_polling", AsyncMock()) as stop:
            yield api, export, launch, stop


async def t_selfdev_foreign_callback():
    with sd_buttons() as (api, _, launch, stop):
        for action in ("ok", "no"):
            await feed(callback_query=cb(f"sd:{action}:17", user=42, mid=900))
            await finish_sd()
        assert not api.called and not launch.called and not stop.called


async def t_selfdev_stale_callback():
    with sd_buttons("b" * 40) as (api, _, launch, stop):
        await feed(callback_query=cb("sd:ok:17", mid=901))
        await finish_sd()
        assert not api.called
        await feed(callback_query=cb("sd:ok:17", mid=900))
        await finish_sd()
        api.assert_awaited_once_with("GET", "pulls/17")
        assert not launch.called and not stop.called


async def t_selfdev_merge():
    with sd_buttons() as (api, export, launch, stop):
        for _ in range(2):
            await feed(callback_query=cb("sd:ok:17", mid=900))
            await finish_sd()
        assert api.await_count == 2 and api.await_args.args == ("PUT", "pulls/17/merge")
        assert api.await_args.kwargs == {"merge_method": "squash", "sha": SD_SHA}
        export.assert_called_once()
        launch.assert_called_once()
        stop.assert_awaited_once()
        assert not B.setting(0, "selfdev_pending")


async def t_selfdev_merge_failed():
    with sd_buttons(merged=False) as (api, export, launch, stop):
        await feed(callback_query=cb("sd:ok:17", mid=900))
        await finish_sd()
        assert api.await_count == 2 and not export.called and not launch.called and not stop.called
        assert "17" in B.setting(0, "selfdev_pending")
        assert "не подтвердил" in S.of("SendMessage")[-1].text


async def t_selfdev_dispatch_failed():
    with sd_buttons() as (_, export, launch, stop):
        launch.return_value = False
        await feed(callback_query=cb("sd:ok:17", mid=900))
        await finish_sd()
        assert export.called and launch.called and stop.await_count == 1
        assert "код уже в main" in S.of("SendMessage")[-1].text


async def t_selfdev_reject():
    with sd_buttons() as (api, _, launch, stop):
        await feed(callback_query=cb("sd:no:17", mid=900))
        await finish_sd()
        assert api.await_args_list[1].args == ("PATCH", "pulls/17") and api.await_args_list[1].kwargs == {"state": "closed"}
        api.assert_awaited_with("DELETE", f"git/refs/heads/{SD_BRANCH}")
        assert not launch.called and not stop.called and not B.setting(0, "selfdev_pending")


async def t_selfdev_reject_retry():
    with sd_buttons() as (api, _, launch, stop):
        pr = next(api.side_effect)
        api.side_effect = [pr, {}, SD.DevError("ошибка удаления"), dict(pr, state="closed"), {}]
        await feed(callback_query=cb("sd:no:17", mid=900))
        await finish_sd()
        assert "17" in B.setting(0, "selfdev_pending")
        await feed(callback_query=cb("sd:no:17", mid=900))
        await finish_sd()
        assert [c.args[0] for c in api.await_args_list] == ["GET", "PATCH", "DELETE", "GET", "DELETE"]
        assert not launch.called and not stop.called and not B.setting(0, "selfdev_pending")


async def t_selfdev_limits():
    with sd_scenario([]) as (commands, prompts, api):
        B.set_setting(0, "selfdev_usage", {"day": "2000-01-01", "count": 5})
        for _ in range(5):
            SD.take_attempt()
        assert B.setting(0, "selfdev_usage") == {"day": B.today(), "count": 5}
        SCRIPT.append([SD_TASK])
        await feed(message=msg("вега улучши себя", user=OWNER))
        await finish_sd()
        assert "5 попыток" in S.of("SendMessage")[-1].text
        async with SD.lock:
            SCRIPT.append([SD_TASK])
            await feed(message=msg("вега улучши себя", user=OWNER))
            await finish_sd()
        assert "уже работаю" in S.of("SendMessage")[-1].text
        assert not commands and not prompts and not api.called


COLLISIUM = -1002976871531


def add_collisium():
    m = msg("привет всем", user=888, name="Юля", chat=COLLISIUM)
    m["chat"]["title"] = "Collisium"
    B.save(upd(message=m).message)


async def t_owner_chats_prompt():
    add_collisium()
    B.db.execute("INSERT OR REPLACE INTO chats VALUES(?,?)", (123, "Личная переписка"))
    with patch.object(B, "HOME_CHAT_ID", COLLISIUM):
        B.set_setting(0, "report_chat", -777)
        B.db.execute("INSERT OR REPLACE INTO chats VALUES(?,?)", (-777, "Совет"))
        for cid in (OWNER, GROUP):
            await feed(message=msg("вега в каких ты группах?", user=OWNER, chat=cid))
            prompt = PROMPTS[-1]
            assert "Твои чаты" in prompt and f"«Collisium» [id {COLLISIUM}] — наша группа" in prompt
            assert "«Совет» [id -777] — чат старост" in prompt and "Личная переписка" not in prompt


async def t_send_to_typo_pin():
    add_collisium()
    SCRIPT.append([{"type": "send_to", "chat": "cOLisIum", "text": "Сбор в 9.", "pin": True}])
    await feed(message=msg("напиши в чат Colisium про сбор и закрепи там", user=OWNER, chat=OWNER))
    sent, ack = S.of("SendMessage")[-2:]
    assert sent.chat_id == COLLISIUM and sent.text == "Сбор в 9." and not sent.reply_parameters
    pin = S.of("PinChatMessage")[-1]
    assert pin.chat_id == COLLISIUM and pin.message_id == S.mid - 1
    assert ack.chat_id == OWNER and ack.text == "отправила в «Collisium»"


async def t_send_to_owner_only():
    add_collisium()
    actions = [{"type": "send_to", "chat": COLLISIUM, "text": "спам", "pin": True},
               {"type": "poll", "chat": COLLISIUM, "question": "когда?", "options": ["утро", "вечер"]},
               {"type": "tag_all", "chat": COLLISIUM, "text": "спам"}]
    start = len(S.calls)
    with patch.object(B, "is_admin", AsyncMock(return_value=True)):
        for cid in (888, GROUP):
            SCRIPT.append(actions)
            await feed(message=msg("вега отправь в Collisium", user=888, chat=cid))
            assert "Твои чаты" not in PROMPTS[-1]
    assert not any(c.chat_id == COLLISIUM for c in S.calls[start:] if hasattr(c, "chat_id"))


async def t_send_to_unknown():
    add_collisium()
    for chat in ("Несуществующая группа", -1002976871532, OWNER):
        n = len(S.of("SendMessage"))
        SCRIPT.append([{"type": "send_to", "chat": chat, "text": "секрет"}])
        await feed(message=msg("отправь в другой чат", user=OWNER, chat=OWNER))
        answer, = S.of("SendMessage")[n:]
        assert answer.chat_id == OWNER and "Collisium" in answer.text and str(COLLISIUM) in answer.text


async def t_send_to_similar_names():
    chats = {GROUP: "Collisium", -777: "Колледж"}
    assert B.find_chat("CAllisiAm", chats) == GROUP
    assert B.find_chat("Collisium", {**chats, -123: "COLLISIUM"}) is None
    assert B.find_chat("Группа 3", {-1: "Группа 1", -2: "Группа 2"}) is None


async def t_remote_poll_tag_all():
    add_collisium()
    SCRIPT.append([{"type": "poll", "chat": str(COLLISIUM), "question": "Идём?", "options": ["да", "нет"]},
                   {"type": "tag_all", "chat": COLLISIUM, "text": "голосуем"}])
    await feed(message=msg("вега создай опрос в Collisium и отметь всех там", user=OWNER))
    assert S.of("SendPoll")[-1].chat_id == COLLISIUM
    tags, ack = S.of("SendMessage")[-2:]
    assert tags.chat_id == COLLISIUM and "tg://user?id=888" in tags.text and "tg://user?id=22" not in tags.text
    assert ack.chat_id == GROUP


async def t_send_to_pin_failed():
    add_collisium()
    S.bad_requests["PinChatMessage"] = "not enough rights"
    SCRIPT.append([{"type": "send_to", "chat": COLLISIUM, "text": "Сбор", "pin": True}])
    await feed(message=msg("отправь и закрепи в Collisium", user=OWNER, chat=OWNER))
    sent, ack = S.of("SendMessage")[-2:]
    assert sent.chat_id == COLLISIUM and ack.chat_id == OWNER and "закрепить не смогла" in ack.text


async def t_group_chat_membership():
    chat = Chat(id=-55555, type="supergroup", title="Практика")
    await B.joined(SimpleNamespace(chat=chat, new_chat_member=SimpleNamespace(status="member")))
    assert B.group_chats()[chat.id] == chat.title
    with patch.object(B, "ALLOWED_CHATS", {GROUP}):
        assert chat.id not in B.group_chats()
    await B.joined(SimpleNamespace(chat=chat, new_chat_member=SimpleNamespace(status="left")))
    assert chat.id not in B.group_chats()


ROSTER_CHAT = -10087001


async def member_update(uid, status, old="left", bot=False):
    user = BOT_USER.model_dump() if bot else dict(id=uid, first_name="Тихон", username="silent", is_bot=False)
    event = {"chat": msg(chat=ROSTER_CHAT)["chat"], "from": msg(user=OWNER)["from"], "date": int(time.time()),
             "old_chat_member": dict(user=user, status=old),
             "new_chat_member": dict(user=user, status=status, until_date=0)}
    await feed(**{"my_chat_member" if bot else "chat_member": event})


@isolated_db
async def t_roster_membership():
    assert {"chat_member", "my_chat_member"} <= set(B.dp.resolve_used_update_types())
    assert "members" in B.STATE_TABLES
    with patch.object(B, "HOME_CHAT_ID", ROSTER_CHAT):
        await member_update(BOT_USER.id, "member", bot=True)
        await member_update(7001, "member")
        assert B.group_people() == [(7001, "Тихон")]
        assert B.unknown_fio() == [(7001, "Тихон", "silent")]
        await B.ask_who(force=True)
        assert "@silent" in S.of("SendMessage")[-1].text
        assert "Тихон - неизвестно" in B.absence_report()
        B.mark(7001, "no", "болеет")
        for status in ("left", "kicked"):
            await member_update(7001, status, "member")
            assert not B.group_people() and not B.unknown_fio() and "болеет" not in B.absence_report()
            await member_update(7001, "member")
        await member_update(BOT_USER.id, "left", "member", bot=True)
        assert B.db.execute("SELECT status FROM members WHERE chat_id=? AND user_id=?",
                            (ROSTER_CHAT, BOT_USER.id)).fetchone() == ("left",)


@isolated_db
async def t_roster_actions():
    with patch.object(B, "HOME_CHAT_ID", ROSTER_CHAT):
        await member_update(7002, "member")
        bulk = [{"type": "roster_add", "name": f"Студент {i}"} for i in range(12)]
        SCRIPT.append(bulk + [{"type": "roster_add", "name": "Панов Тихон", "username": "@Silent"}])
        await feed(message=msg("добавь в список\n" + "\n".join(a["name"] for a in bulk), user=OWNER, chat=OWNER))
        assert len(B.group_people()) == 13 and not B.unknown_fio()
        assert B.setting(0, "fio")["7002"] == "Панов Тихон"
        assert "Панов Тихон - неизвестно" in B.absence_report()
        assert B.roster_add("Студент 1") < 0 and len(B.group_people()) == 13
        SCRIPT.append([{"type": "roster_remove", "user_id": 7002}, {"type": "roster_remove", "name": "Студент 1"}])
        await feed(message=msg("вега убери из списка", user=OWNER))
        assert len(B.group_people()) == 11 and "Панов" not in B.absence_report()
        assert "Студент 1 - " not in B.absence_report()
        assert not await B.tag_all(ROSTER_CHAT, "")
        assert B.roster_add("Панов Тихон", "@silent") == 7002


@isolated_db
async def t_roster_owner_only():
    with patch.object(B, "HOME_CHAT_ID", ROSTER_CHAT), patch.object(B, "is_admin", AsyncMock(return_value=True)):
        uid = B.roster_add("Секрет ФИО")
        n = len(S.of("SendMessage"))
        await feed(message=msg("/roster", user=11))
        SCRIPT.append([{"type": "roster_add", "name": "Чужой"}, {"type": "roster_remove", "user_id": uid},
                       {"type": "roster_show"}])
        await feed(message=msg("вега кто в группе", user=11))
        assert "Состав группы" not in PROMPTS[-1] and len(S.of("SendMessage")) == n
        assert B.group_people() == [(uid, "Секрет ФИО")]
        await member_update(7003, "member")
        await feed(message=msg("/roster", user=OWNER))
        sent = S.of("SendMessage")[-1]
        assert sent.chat_id == OWNER and "без Telegram" in sent.text and "без Start" in sent.text
        await feed(message=msg("/start", user=7003, chat=7003))
        SCRIPT.append([{"type": "roster_show"}])
        await feed(message=msg("кто в группе", user=OWNER, chat=OWNER))
        assert "@silent" in S.of("SendMessage")[-1].text and "без Start" not in S.of("SendMessage")[-1].text


@isolated_db
async def t_roster_export_import():
    from tools import export_members
    async def dialogs():
        yield SimpleNamespace(id=ROSTER_CHAT, is_group=True, entity=SimpleNamespace(participants_count=3))

    async def participants(chat):
        for uid, nick, bot in [(7101, "alex", False), (7102, None, False), (7103, "other_bot", True)]:
            yield SimpleNamespace(id=uid, first_name="Алексей", last_name=str(uid), username=nick, bot=bot)

    client = SimpleNamespace(iter_dialogs=dialogs, iter_participants=participants)
    with patch.object(export_members, "HERE", TMP), patch.object(B, "HOME_CHAT_ID", ROSTER_CHAT):
        await export_members.export(client, ROSTER_CHAT)
        raw = (TMP / "members.json").read_bytes()
        doc = {"file_id": "members", "file_unique_id": "m", "file_name": "members.json"}
        B.roster_add("Алексеев Алексей", "@alex")
        with patch.object(B.bot, "download", AsyncMock(side_effect=lambda _: io.BytesIO(raw))) as download:
            n = len(PROMPTS)
            await feed(message=dict(msg(user=21, chat=21), document=doc))
            download.assert_not_awaited()
            for new in (2, 0):
                await feed(message=dict(msg(user=OWNER, chat=OWNER), document=doc))
                assert S.of("SendMessage")[-1].text == f"импортировала 2 человек, новых {new}"
            assert len(PROMPTS) == n
        assert B.group_people() == [(7101, "Алексей 7101"), (7102, "Алексей 7102")]
        assert B.unknown_fio() == [(7102, "Алексей 7102", None)]
        assert B.db.execute("SELECT fio,source FROM members WHERE user_id=7101").fetchone() == ("Алексеев Алексей", "import")
        assert "Алексеев Алексей" in B.absence_report() and "7103" not in B.absence_report()
        for invalid in (b'{', b'[{"id":7104},{}]', b'{"chat_id":-2,"members":[{"id":7105}]}'):
            with patch.object(B.bot, "download", AsyncMock(return_value=io.BytesIO(invalid))):
                await feed(message=dict(msg(user=OWNER, chat=OWNER), document=doc))
                assert "проверь" in S.of("SendMessage")[-1].text
        assert len(B.group_people()) == 2
        await member_update(7102, "left", "member")
        B.import_members(raw)
        assert 7102 not in dict(B.group_people()), "старая выгрузка вернула вышедшего участника"


@isolated_db
async def t_roster_admins_prompt():
    admin = SimpleNamespace(status="creator", user=User(id=7201, is_bot=False, first_name="Игорь", username="igor"))
    with patch.object(B, "HOME_CHAT_ID", ROSTER_CHAT), patch.object(B.bot, "get_chat_member_count", AsyncMock(return_value=7)), \
            patch.object(B.bot, "get_chat_administrators", AsyncMock(return_value=[admin])):
        await B.refresh_roster()
        assert B.setting(ROSTER_CHAT, "total") == 7
        B.set_fio(7201, "Иванов Игорь")
        await member_update(7202, "member")
        for cid in (OWNER, GROUP):
            await feed(message=msg("вега состав группы", user=OWNER, chat=cid))
            assert "Состав группы: всего 7 по Telegram" in PROMPTS[-1]
            assert "Игорь @igor — Иванов Игорь" in PROMPTS[-1] and "Тихон @silent — ?" in PROMPTS[-1]
            assert "в списке 2, из них без ФИО 1, не знаю ещё 5 человек" in PROMPTS[-1]


@isolated_db
async def t_roster_migration():
    with patch.object(B, "HOME_CHAT_ID", ROSTER_CHAT):
        B.db.executemany("INSERT INTO messages(chat_id,msg_id,user_id,name,date) VALUES(?,?,?,?,?)",
                         [(ROSTER_CHAT, uid, uid, "Бывший" if uid == 7301 else "Маша", int(time.time()))
                          for uid in (7301, 7302)])
        await member_update(7301, "left", "member")
        B.set_setting(0, "fio", {"7302": "Попова Мария"})
        B.seed_members()
        assert B.group_people() == [(7302, "Маша")]
        assert "Попова Мария" in B.absence_report()
        B.roster_remove("Попова Мария")
        B.seed_members()
        assert not B.group_people()


async def t_menu_stale_banner():
    from aiogram.exceptions import TelegramBadRequest as TBR
    M.RICH["ok"], M.ACTIVE = True, {}
    B.set_setting(0, M.bkey("home"), "OLD_BOT_FILE_ID")
    real, seen = S.make_request, {"n": 0}
    async def reject_old(bot, method, timeout=None):
        if type(method).__name__ == "SendRichMessage" and "OLD_BOT_FILE_ID" in str(method.rich_message.media):
            seen["n"] += 1
            raise TBR(method=method, message="Bad Request: wrong file identifier/HTTP URL specified")
        return await real(bot, method, timeout)
    S.make_request = reject_old
    try:
        n = len(S.of("SendRichMessage"))
        await feed(message=msg("/menu", user=OWNER, chat=OWNER, name="Староста"))
        assert seen["n"] == 1 and len(S.of("SendRichMessage")) == n + 1, "со второй попытки меню ушло с файлом"
        assert B.setting(0, M.bkey("home")) != "OLD_BOT_FILE_ID"
    finally:
        S.make_request = real


@isolated_db
async def t_attendance_access():
    B.set_setting(0, "home_chat", GROUP)
    B.set_setting(0, "report_chat", -777)
    with B.db:
        B.save_member(GROUP, 8301, "Юра", "Reader", "member", "message")
        B.save_member(GROUP, 8302, "Оля", "Other", "administrator", "admins")
    B.mark(8302, "late", "ПРИЧИНА_8302")
    n, p = len(S.of("SendMessage")), len(PROMPTS)
    await feed(message=msg("/access +8302", user=8301, chat=8301))
    await feed(message=msg("/access +8302", user=OWNER))
    await feed(message=msg("открой доступ к сводке @Reader", user=8302, chat=8302))
    assert not B.att_readers()
    user = User(id=8301, is_bot=False, first_name="Юра", username="reader")
    entry = ChatMemberMember(user=user, status="member")
    with patch.object(B.bot, "get_chat_member", AsyncMock(return_value=entry)):
        await feed(message=msg("Вега, дай доступ к сводке @Reader", user=OWNER, chat=OWNER))
    assert B.att_readers() == {8301} and 8301 not in B.OWNER_IDS
    await feed(message=msg("/access", user=OWNER, chat=OWNER))
    assert "@reader" in S.of("SendMessage")[-1].text and "8301" in S.of("SendMessage")[-1].text
    await feed(message=msg("/who", user=8301))
    assert S.of("SendMessage")[-1].chat_id == 8301 and "ПРИЧИНА_8302" in S.of("SendMessage")[-1].text
    await feed(message=msg("/report", user=8301, chat=8301))
    assert "Отсутствующие за" in S.of("SendMessage")[-1].text
    await B.send_report()
    assert {c.chat_id for c in S.of("SendMessage")[-2:]} == {OWNER, 8301}
    B.set_setting(0, "roll", dict(asked=[8302], day=B.today()))
    await B.check_all_answered()
    assert {c.chat_id for c in S.of("SendMessage")[-2:]} == {OWNER, 8301}
    assert all(c.chat_id in (OWNER, 8301) and c.protect_content for c in S.of("SendMessage")[n:])
    with patch.object(B.bot, "get_chat_member", AsyncMock(side_effect=RuntimeError)):
        assert not await B.att_private(8301, "закрыто")
    await feed(message=msg("Запрети сводку @Reader", user=OWNER, chat=OWNER))
    assert not B.att_readers()
    await feed(message=msg("/access +8301", user=OWNER, chat=OWNER))
    await feed(message=msg("/access +8302", user=OWNER, chat=OWNER))
    assert B.att_readers() == {8301, 8302}
    await feed(message=msg("/access -8301", user=OWNER, chat=OWNER))
    assert B.att_readers() == {8302}
    await feed(message=msg("/access clear", user=OWNER, chat=OWNER))
    assert not B.att_readers() and len(PROMPTS) == p
    # Ник из кэша не совпал с текущим ником по данным Telegram.
    await feed(message=msg("/access +@reader", user=OWNER, chat=OWNER))
    assert not B.att_readers()
    assert not B.db.execute("SELECT 1 FROM messages WHERE text LIKE '%ПРИЧИНА_8302%'").fetchone()


@isolated_db
async def t_attendance_denied():
    B.set_setting(0, "home_chat", GROUP)
    B.mark(8302, "no", "СЕКРЕТ_8302")
    n, p = len(S.of("SendMessage")), len(PROMPTS)
    for text in ("/who", "/report", "Вега, кто сегодня не будет?", "Вега, покажи результаты переклички"):
        await feed(message=msg(text, user=21, chat=21))
        await feed(message=msg(text, user=21))
    await B.run(upd(message=msg("вега", user=21)).message,
                [{"type":"reply", "text":"СЕКРЕТ_8302"}, {"type":"attendance_report"}], True)
    sent = S.of("SendMessage")[n:]
    assert len(PROMPTS) == p and len(sent) == 4
    assert all(c.chat_id == 21 and "СЕКРЕТ" not in c.text and "/checkin" in c.text for c in sent)
    assert all(k not in {"who", "report", "access"} for k, _ in B.PUBLIC_COMMANDS + B.GROUP_COMMANDS)
    assert "СЕКРЕТ_8302" not in B.att_block() + B.att_block(21)
    old = msg("Перекличка 17.12\n❌ не буду — 1: СЕКРЕТ_8302", user=BOT_USER.id)
    B.save(upd(message=old).message)
    await feed(message=msg("вега о чём речь?", user=21, reply_to=old))
    assert len(PROMPTS) > p and "СЕКРЕТ_8302" not in PROMPTS[-1]


@isolated_db
async def t_attendance_owner_menu():
    B.set_setting(0, "home_chat", GROUP)
    B.mark(8325, "no", "причина из лички")
    mid = await open_menu()
    assert "m:access" in S.of("SendRichMessage")[-1].rich_message.html
    for action, expected in (("access", "/access"), ("who", "причина из лички"), ("report", "Отсутствующие за")):
        n = len(S.of("SendMessage"))
        await feed(callback_query=cb("m:" + action, user=8325, mid=mid))
        assert len(S.of("SendMessage")) == n
        await feed(callback_query=cb("m:" + action, mid=mid))
        out = S.of("SendMessage")[-1]
        assert out.chat_id == OWNER and out.protect_content and expected in out.text
    # Основной чат не перенимает личную переписку через образцы для режима копирования.
    B.save(upd(message=msg("подробности из ЛС", user=8325, chat=8325)).message)
    assert "подробности из ЛС" not in B.style_of(8325, GROUP)[1]
    with patch.dict(B.dirty, v=False):
        await feed(message=msg("/access +8325", user=OWNER, chat=OWNER))
        assert B.dirty["v"] and B.att_readers() == {8325}
        with patch.object(B, "HOME_CHAT_ID", -555000):
            assert not B.att_readers()


@isolated_db
async def t_attendance_cards():
    B.set_setting(0, "home_chat", GROUP)
    B.set_setting(0, "roll", {"day": B.today(), "asked": [], "q": "СЕКРЕТ_8302"})
    B.mark(8302, "no", "СЕКРЕТ_8302")
    old = M.ACTIVE.copy()
    await feed(message=msg("/start", user=8320, name="Новый", chat=8320))
    assert S.of("SendRichMessage")[-1].chat_id == 8320
    assert "СЕКРЕТ" not in S.of("SendRichMessage")[-1].rich_message.html
    for key in ("late", "yes"):
        await feed(callback_query=cb(f"att:{key}:{B.today()}", user=8320))
        assert B.own_mark(8320, B.today()) == key
        rich = S.of("EditMessageText")[-1].rich_message.html
        assert B.ATT[key] in rich and "✓ " in rich and "СЕКРЕТ" not in rich and rich.count("<tg-button ") == 4
    for bad in ("att:no:1999-01-01", "att:no", "att:no:" + B.today() + ":1"):
        await feed(callback_query=cb(bad, user=8320))
    spoof = cb("att:no:" + B.today(), user=8320)
    spoof["message"]["chat"] = {"id": 8302, "type":"private"}
    await feed(callback_query=spoof)
    assert B.own_mark(8320, B.today()) == "yes"
    with patch.dict(S.bad_requests, SendRichMessage="unsupported rich"):
        await feed(message=msg("/checkin", user=8320, chat=8320))
        photo = S.of("SendPhoto")[-1]
        assert photo.protect_content and "буду" in photo.caption and len(photo.reply_markup.inline_keyboard) == 2
        click = cb("att:no:" + B.today(), user=8320)
        click["message"]["photo"] = [{"file_id":"banner", "file_unique_id":"b", "width":10, "height":10}]
        await feed(callback_query=click)
        assert "не буду" in S.of("EditMessageCaption")[-1].caption
    with patch.dict(S.bad_requests, SendRichMessage="unsupported rich", SendPhoto="too large"):
        await feed(message=msg("/checkin", user=8320, chat=8320))
        fallback = S.of("SendMessage")[-1]
        assert fallback.protect_content and fallback.reply_markup and "СЕКРЕТ" not in fallback.text
    assert M.ACTIVE == old


async def main():
    tests = [v for k, v in globals().items() if k.startswith("t_")]
    failed = 0
    for t in tests:
        try:
            await t()
            print(f"  ok   {t.__name__[2:]}")
        except Exception:
            failed += 1
            print(f"  FAIL {t.__name__[2:]}\n" + traceback.format_exc())
    print(f"\n{len(tests) - failed}/{len(tests)} прошло")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
