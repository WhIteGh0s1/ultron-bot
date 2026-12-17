"""Локальная выгрузка состава группы через аккаунт старосты. В чаты ничего не отправляет."""
import argparse
import asyncio
import json
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME_CHAT_ID = -1002976871531


async def export(client, chat_id: int):
    # В новой сессии для закрытой группы сначала нужен access_hash из списка диалогов.
    async for dialog in client.iter_dialogs():
        if dialog.id == chat_id and dialog.is_group:
            break
    else:
        raise SystemExit("Группа не найдена. Проверь ID и аккаунт, под которым вошёл.")

    started = int(time.time())
    users = []
    async for u in client.iter_participants(dialog.entity):
        users.append({"id": u.id, "first_name": u.first_name or "", "last_name": u.last_name or "",
                      "username": u.username or "", "is_bot": bool(u.bot)})
    if not users:
        raise SystemExit("Telegram не вернул участников. Проверь доступ к списку группы.")
    total = getattr(dialog.entity, "participants_count", None)
    if total and len(users) < total:
        print(f"Внимание! Telegram показал только {len(users)} из {total}. Проверь права на просмотр участников.")
    path = HERE / "members.json"
    data = {"chat_id": chat_id, "exported_at": started, "members": users}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Выгружено {len(users)} участников (включая ботов) в {path}")
    print("отправь этот файл Веге в личку")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chat_id", nargs="?", type=int, default=HOME_CHAT_ID, help="ID группы, по умолчанию Collisium")
    args = parser.parse_args()
    from telethon import TelegramClient
    from telethon.errors import ChatAdminRequiredError, ChannelPrivateError

    print("Возьми api_id и api_hash на https://my.telegram.org → API development tools")
    api_id = int(input("api_id: ").strip())
    api_hash = input("api_hash: ").strip()
    session = HERE / ".tg_session"
    session.mkdir(exist_ok=True)
    client = TelegramClient(str(session / "account"), api_id, api_hash)
    try:
        await client.start(phone=lambda: input("Телефон с кодом страны: ").strip(),
                           code_callback=lambda: input("Код входа из Telegram: ").strip())
        await export(client, args.chat_id)
    except (ChatAdminRequiredError, ChannelPrivateError):
        raise SystemExit("Telegram закрыл доступ к списку. Проверь аккаунт и права администратора группы.")
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
