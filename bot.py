import asyncio
import html
import logging
import os
import random
import re
import sqlite3
import time
from datetime import timedelta

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (CallbackQuery, ChatMemberUpdated, ChatPermissions,
                           InlineKeyboardButton, InlineKeyboardMarkup, Message)

import card
import countries
import eco
import guard
import mafia
import pole

# Вставьте токен между кавычками. Репозиторий с токеном должен быть PRIVATE!
# Если оставить пустым, бот возьмёт токен из GitHub Secrets (BOT_TOKEN).
TOKEN = ""

MAX_WARNS = 3
dp = Dispatcher()
dp.include_router(mafia.router)
dp.include_router(guard.router)

db = sqlite3.connect(os.getenv("DB_PATH", "bot.db"))
db.executescript("""
CREATE TABLE IF NOT EXISTS users(chat INT, id INT, username TEXT, name TEXT, PRIMARY KEY(chat, id));
CREATE TABLE IF NOT EXISTS roles(chat INT, priority INT, name TEXT, PRIMARY KEY(chat, priority));
CREATE TABLE IF NOT EXISTS user_roles(chat INT, user INT, priority INT, PRIMARY KEY(chat, user));
CREATE TABLE IF NOT EXISTS warns(chat INT, user INT, count INT, PRIMARY KEY(chat, user));
CREATE TABLE IF NOT EXISTS punished(chat INT, user INT, kind TEXT, PRIMARY KEY(chat, user, kind));
CREATE TABLE IF NOT EXISTS croc(chat INT PRIMARY KEY, host INT, word TEXT, ts REAL);
""")


def run(sql, *args):
    with db:
        return db.execute(sql, args).fetchall()


def remember(chat_id, user):
    if user and not user.is_bot:
        if user.username:  # username мог перейти к другому человеку
            run("UPDATE users SET username=NULL WHERE chat=? AND username=?",
                chat_id, user.username.lower())
        run("INSERT OR REPLACE INTO users VALUES(?,?,?,?)", chat_id, user.id,
            (user.username or "").lower() or None, user.full_name)


guard.init(run)
eco.init(run)
countries.init(run)
run("CREATE TABLE IF NOT EXISTS stats(chat INT, user INT, count INT, PRIMARY KEY(chat, user))")


def mention(user_id, name):
    return f'<a href="tg://user?id={user_id}">{html.escape(name)}</a>'


@dp.message.outer_middleware()
async def track_users(handler, message: Message, data):
    if await guard.check(message, data["bot"], is_admin):
        return
    if message.from_user and not message.from_user.is_bot and message.chat.type != "private":
        if not (message.text or "").startswith("/"):
            run("INSERT INTO stats VALUES(?,?,1) ON CONFLICT(chat, user) DO UPDATE SET count=count+1",
                message.chat.id, message.from_user.id)
    remember(message.chat.id, message.from_user)
    if message.reply_to_message:
        remember(message.chat.id, message.reply_to_message.from_user)
    for user in message.new_chat_members or []:
        remember(message.chat.id, user)
    return await handler(message, data)


async def is_admin(m: Message, bot: Bot, need_restrict=False):
    if m.sender_chat:  # анонимный админ или привязанный канал
        if m.sender_chat.id == m.chat.id:
            return True
        return (await bot.get_chat(m.chat.id)).linked_chat_id == m.sender_chat.id
    member = await bot.get_chat_member(m.chat.id, m.from_user.id)
    if member.status == "creator":
        return True
    if member.status != "administrator":
        return False
    return not need_restrict or member.can_restrict_members


def get_target(m: Message, args: list):
    """Возвращает (id, имя) и убирает @username/ID из args."""
    if args and (args[0].startswith("@") or (args[0].isdigit() and len(args[0]) > 5)):
        value = args.pop(0)
        column = "username" if value.startswith("@") else "id"
        rows = run(f"SELECT id, name FROM users WHERE chat=? AND {column}=?",
                   m.chat.id, value.lstrip("@").lower())
        if rows:
            return rows[0]
        return (int(value), value) if value.isdigit() else None
    reply = m.reply_to_message
    if reply and not reply.forum_topic_created and not reply.sender_chat:
        if reply.from_user and not reply.from_user.is_bot:
            return reply.from_user.id, reply.from_user.full_name
    return None


def parse_duration(args: list):
    if args:
        match = re.fullmatch(r"(\d{1,6})([мчд])", args[0].lower())
        if match:
            args.pop(0)
            unit = {"м": "minutes", "ч": "hours", "д": "days"}[match[2]]
            delta = timedelta(**{unit: int(match[1])})
            return min(max(delta, timedelta(minutes=1)), timedelta(days=365))
    return None


HELP = """<b>Модерация</b> (ответом или @username)
/мут @user 10м причина (м, ч, д; без срока навсегда)
/размут, /бан, /разбан, /кик
/варн, /разварн (3 варна = бан)

<b>Роли</b>
/роль Разработчик (99) — создать
/уроль 99 — удалить
/дроль @user 99 — выдать
/броль @user — снять
/стафф — список
/банлист, /мутлист — кто в бане и муте
/del — удалить сообщение (ответом)

<b>Игра</b>
/кнб — камень, ножницы, бумага
/крок — крокодил, /крокстоп — остановить
/тишина 10м, /тишина стоп — тишина в чате
/зов текст — позвать всех
/настро — фильтры; /слово+, /слово-, /слова
/стата — карточка со статистикой
/пч — поле чудес, /пчстоп — остановить
/игры — экономика и казино
/страны_помощь — страны и войны
/уровни — как растёт уровень
/мафия — набор, /мстарт — начать, /мстоп — остановить"""


async def create_role(m, args):
    match = re.fullmatch(r"(.{1,50}?)\s*\(?\b(\d{1,6})\)?", " ".join(args))
    if not match:
        return "Формат: /роль Разработчик (99)"
    name, priority = match[1].strip(), int(match[2])
    if run("SELECT 1 FROM roles WHERE chat=? AND priority=?", m.chat.id, priority):
        return f"Приоритет {priority} уже занят."
    run("INSERT INTO roles VALUES(?,?,?)", m.chat.id, priority, name)
    return f"Роль «{html.escape(name)}» ({priority}) создана."


async def delete_role(m, args):
    if len(args) != 1 or not args[0].isdecimal():
        return "Формат: /уроль 99"
    priority = int(args[0])
    if not run("SELECT 1 FROM roles WHERE chat=? AND priority=?", m.chat.id, priority):
        return "Такой роли нет."
    run("DELETE FROM roles WHERE chat=? AND priority=?", m.chat.id, priority)
    run("DELETE FROM user_roles WHERE chat=? AND priority=?", m.chat.id, priority)
    return f"Роль с приоритетом {priority} удалена."


async def give_role(m, args):
    target = get_target(m, args)
    if not target or len(args) != 1 or not args[0].isdecimal():
        return "Формат: /дроль @user 99 или ответом: /дроль 99"
    rows = run("SELECT name FROM roles WHERE chat=? AND priority=?", m.chat.id, int(args[0]))
    if not rows:
        return "Такой роли нет."
    run("INSERT OR REPLACE INTO user_roles VALUES(?,?,?)", m.chat.id, target[0], int(args[0]))
    return f"{mention(*target)} получает роль «{html.escape(rows[0][0])}»."


async def take_role(m, args):
    target = get_target(m, args)
    if not target:
        return "Укажите @username или ответьте на сообщение."
    run("DELETE FROM user_roles WHERE chat=? AND user=?", m.chat.id, target[0])
    return f"Роль с {mention(*target)} снята."


async def staff(m, args):
    lines = ["<b>Стафф</b>"]
    for priority, name in run("SELECT priority, name FROM roles WHERE chat=? ORDER BY priority DESC", m.chat.id):
        people = run("""SELECT r.user, COALESCE(u.name, r.user) FROM user_roles r
                        LEFT JOIN users u ON u.chat=r.chat AND u.id=r.user
                        WHERE r.chat=? AND r.priority=?""", m.chat.id, priority)
        names = ", ".join(mention(i, str(n)) for i, n in people) or "—"
        lines.append(f"{html.escape(name)} ({priority}): {names}")
    return "\n".join(lines) if len(lines) > 1 else "Ролей пока нет."


def mark(chat, user, kind, on=True):
    if on:
        run("INSERT OR IGNORE INTO punished VALUES(?,?,?)", chat, user, kind)
    else:
        run("DELETE FROM punished WHERE chat=? AND user=? AND kind=?", chat, user, kind)


async def punish_list(m, bot, kind):
    lines = []
    rows = run("""SELECT p.user, COALESCE(u.name, p.user) FROM punished p
                  LEFT JOIN users u ON u.chat=p.chat AND u.id=p.user
                  WHERE p.chat=? AND p.kind=?""", m.chat.id, kind)
    for uid, name in rows:
        member = await bot.get_chat_member(m.chat.id, uid)
        active = member.status == ("kicked" if kind == "ban" else "restricted")
        if active and kind == "mute":
            active = not member.can_send_messages
        if active:
            lines.append(f"• {mention(uid, str(name))}")
        else:  # срок истёк или сняли вручную
            mark(m.chat.id, uid, kind, False)
    title = "Забаненные" if kind == "ban" else "В муте"
    return f"<b>{title}</b>\n" + ("\n".join(lines[:50]) or "Список пуст.")


def normalize(word):
    return " ".join(word.lower().replace("ё", "е").split())


async def host_message(bot, chat_id, user):
    run("INSERT OR REPLACE INTO croc VALUES(?,?,NULL,?)", chat_id, user.id, time.time())
    url = f"https://t.me/{(await bot.me()).username}?start=croc_{chat_id}"
    button = InlineKeyboardButton(text="Загадать слово", url=url)
    await bot.send_message(
        chat_id, f"🐊 Ведущий: {mention(user.id, user.full_name)}. Загадайте слово в личке бота.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[button]]))


@dp.callback_query(F.data.startswith("croc:"))
async def croc_offer(call: CallbackQuery, bot: Bot):
    _, winner, answer = call.data.split(":")
    if call.from_user.id != int(winner):
        return await call.answer("Это предложение не вам.", show_alert=True)
    chat_id = call.message.chat.id
    await call.message.edit_reply_markup(reply_markup=None)
    if answer == "no":
        await call.message.answer("Отказ принят. Напишите /крок, чтобы стать ведущим.")
    elif run("SELECT 1 FROM croc WHERE chat=?", chat_id):
        await call.message.answer("Игра уже идёт.")
    else:
        await host_message(bot, chat_id, call.from_user)
    await call.answer()


async def moderate(m: Message, bot: Bot, cmd: str, args: list):
    target = get_target(m, args)
    if not target:
        return "Ответьте на сообщение или укажите @username (того, кто уже писал в чат)."
    uid, chat = target[0], m.chat.id
    who = mention(*target)
    member = await bot.get_chat_member(chat, uid)
    if member.status in ("creator", "administrator") or uid == bot.id:
        return "Админов и владельца наказывать нельзя."

    if cmd == "мут":
        duration = parse_duration(args)
        await bot.restrict_chat_member(chat, uid, ChatPermissions(can_send_messages=False),
                                       until_date=duration)
        mark(chat, uid, "mute")
        text = f"{who} в муте" + (f" на {duration}." if duration else " навсегда.")
    elif cmd == "размут":
        if member.status != "restricted":
            return "Пользователь не в муте."
        saved = run("SELECT perms FROM silence WHERE chat=?", chat)
        defaults = (ChatPermissions.model_validate_json(saved[0][0]) if saved
                    else (await bot.get_chat(chat)).permissions)
        await bot.restrict_chat_member(chat, uid, defaults)
        mark(chat, uid, "mute", False)
        text = f"{who} снова может писать."
    elif cmd == "бан":
        await bot.ban_chat_member(chat, uid)
        mark(chat, uid, "ban")
        text = f"{who} забанен."
    elif cmd == "разбан":
        await bot.unban_chat_member(chat, uid, only_if_banned=True)
        mark(chat, uid, "ban", False)
        text = f"{who} разбанен."
    elif cmd == "кик":
        await bot.ban_chat_member(chat, uid)
        await bot.unban_chat_member(chat, uid)
        text = f"🚪 {who} исключён из группы."
        mark(chat, uid, "ban", False)
    else:
        rows = run("SELECT count FROM warns WHERE chat=? AND user=?", chat, uid)
        count = rows[0][0] if rows else 0
        count = count + 1 if cmd == "варн" else max(count - 1, 0)
        if count >= MAX_WARNS:
            await bot.ban_chat_member(chat, uid)
            mark(chat, uid, "ban")
            count = 0
            text = f"{who} получил {MAX_WARNS} варна и забанен."
        else:
            text = f"{who}: варнов {count}/{MAX_WARNS}."
        run("INSERT OR REPLACE INTO warns VALUES(?,?,?)", chat, uid, count)
    if args and cmd in ("мут", "бан", "кик", "варн"):
        text += f"\nПричина: {html.escape(' '.join(args))}"
    return text


ROLE_COMMANDS = {"роль": create_role, "уроль": delete_role, "дроль": give_role, "броль": take_role}
MOD_COMMANDS = {"мут", "размут", "бан", "разбан", "кик", "варн", "разварн"}
RPS = {"r": "🪨 Камень", "s": "✂️ Ножницы", "p": "📄 Бумага"}
BEATS = {"r": "s", "s": "p", "p": "r"}


@dp.message(F.text.startswith("/"))
async def commands(m: Message, bot: Bot):
    head, *args = m.text.split()
    cmd, _, botname = head[1:].lower().partition("@")
    if botname and botname != (await bot.me()).username.lower():
        return
    if cmd == "start" and m.chat.type == "private" and args and args[0].startswith("croc_"):
        changed = run("UPDATE croc SET ts=? WHERE chat=? AND host=? AND word IS NULL RETURNING 1",
                      time.time(), args[0][5:], m.from_user.id)
        return await m.answer("Напишите слово одним сообщением." if changed
                              else "Вы сейчас не ведущий.")
    if cmd == "start" and m.chat.type == "private" and args == ["pch"]:
        return await m.answer("Напишите слово одним сообщением.")
    if cmd in ("пч", "пчстоп"):
        return await pole.command(m, cmd, bot, is_admin)
    if cmd in ("start", "help", "помощь"):
        return await m.reply(HELP)
    if cmd == "страны_помощь":
        return await m.reply(countries.HELP)
    if cmd == "уровни":
        return await m.reply("📈 Уровень растёт от сообщений:\n" + "\n".join(
            f"{n} уровень — от {10 * (n - 1) ** 2}" for n in range(1, 11)))
    if cmd in countries.COMMANDS:
        async def notify(user_id, text):
            try:
                await bot.send_message(user_id, text)
                return True
            except TelegramAPIError:
                return False
        return await countries.command(m, cmd, args, notify)
    if cmd == "стата":
        if m.chat.type == "private" or m.sender_chat:
            return await m.reply("Работает в группе, от своего имени.")
        try:
            return await card.send(m, args, bot, run, get_target, eco.get, countries.label)
        except TelegramAPIError as error:
            logging.warning("Стата: %s", error)
            return await m.reply("Не получилось. Проверьте мои права.")
    if cmd in eco.COMMANDS:
        return await eco.command(m, cmd, args, get_target)
    if cmd not in {"кнб", "rps", "стафф", "банлист", "мутлист", "del", "крок", "крокодил", "крокстоп", *mafia.COMMANDS, *guard.COMMANDS, *ROLE_COMMANDS, *MOD_COMMANDS}:
        return
    if m.chat.type == "private":
        return await m.reply("Эта команда работает только в группе.")
    if cmd in ("кнб", "rps"):
        buttons = [InlineKeyboardButton(text=v, callback_data=f"rps:{m.from_user.id}:{k}")
                   for k, v in RPS.items()]
        return await m.reply("Выбирай:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[buttons]))
    if cmd in ("крок", "крокодил"):
        if m.sender_chat:
            return await m.reply("Играть можно только от своего имени.")
        if run("SELECT 1 FROM croc WHERE chat=?", m.chat.id):
            return await m.reply("Игра уже идёт. Остановить: /крокстоп")
        return await host_message(bot, m.chat.id, m.from_user)
    if cmd == "крокстоп":
        rows = run("SELECT host FROM croc WHERE chat=?", m.chat.id)
        if not rows:
            return await m.reply("Игра не идёт.")
        if m.from_user.id != rows[0][0] and not await is_admin(m, bot):
            return await m.reply("Остановить может ведущий или админ.")
        run("DELETE FROM croc WHERE chat=?", m.chat.id)
        return await m.reply("Игра остановлена.")
    if cmd in mafia.COMMANDS:
        return await mafia.command(m, cmd, bot, is_admin)
    if cmd in guard.COMMANDS:
        try:
            return await guard.command(m, cmd, args, bot, is_admin, parse_duration)
        except TelegramAPIError as error:
            logging.warning("Telegram: %s", error)
            return await m.reply("Не получилось. Проверьте мои права админа.")
    if cmd == "стафф":
        return await m.reply(await staff(m, args))
    try:
        if not await is_admin(m, bot, need_restrict=cmd in MOD_COMMANDS):
            return await m.reply("Недостаточно прав.")
        if cmd == "del":
            if not m.reply_to_message:
                return await m.reply("Ответьте на сообщение командой /del")
            if not m.sender_chat:
                member = await bot.get_chat_member(m.chat.id, m.from_user.id)
                if member.status != "creator" and not member.can_delete_messages:
                    return await m.reply("Нет права удалять сообщения.")
            try:
                await m.reply_to_message.delete()
                await m.delete()
            except TelegramAPIError:
                await m.reply("Не удалил. Дайте мне право «Удаление сообщений».")
            return
        if cmd in ("банлист", "мутлист"):
            text = await punish_list(m, bot, "ban" if cmd == "банлист" else "mute")
        elif cmd in MOD_COMMANDS:
            text = await moderate(m, bot, cmd, args)
        else:
            text = await ROLE_COMMANDS[cmd](m, args)
        await m.reply(text)
    except TelegramAPIError as error:
        logging.warning("Telegram: %s", error)
        await m.reply("Не получилось. Проверьте, что я админ с правом блокировки и это супергруппа.")


@dp.message(F.text)
async def croc_words(m: Message):
    if await pole.text(m):
        return
    if m.chat.type == "private":
        rows = run("SELECT chat FROM croc WHERE host=? AND word IS NULL ORDER BY ts DESC",
                   m.from_user.id)
        if not rows:
            return
        word = normalize(m.text)
        if not 2 <= len(word) <= 40:
            return await m.answer("Слово должно быть от 2 до 40 символов.")
        if guard.is_bad(word):
            return await m.answer("Такое слово нельзя. Загадайте приличное.")
        run("UPDATE croc SET word=?, ts=? WHERE chat=?", word, time.time(), rows[0][0])
        await m.answer("Принято! Объясняйте слово в группе, не называя его.")
        return await m.bot.send_message(rows[0][0], "🐊 Слово загадано, угадывайте!")
    rows = run("SELECT host, word FROM croc WHERE chat=?", m.chat.id)
    if not rows or m.sender_chat or m.from_user.id == rows[0][0]:
        return
    if normalize(m.text).strip(".,!?") != rows[0][1]:
        return
    run("DELETE FROM croc WHERE chat=?", m.chat.id)
    buttons = [InlineKeyboardButton(text=t, callback_data=f"croc:{m.from_user.id}:{a}")
               for t, a in (("✅ Принять", "yes"), ("❌ Отказаться", "no"))]
    await m.reply(f"🎉 Верно! Слово: <b>{html.escape(rows[0][1])}</b>\nСтать ведущим?",
                  reply_markup=InlineKeyboardMarkup(inline_keyboard=[buttons]))


@dp.callback_query(F.data.startswith("rps:"))
async def play(call: CallbackQuery):
    _, owner, choice = call.data.split(":")
    if call.from_user.id != int(owner):
        return await call.answer("Это не ваша игра. Напишите /кнб", show_alert=True)
    mine = random.choice(list(RPS))
    result = "Ничья 🤝" if mine == choice else "Вы выиграли 🎉" if BEATS[choice] == mine else "Я выиграл 😎"
    await call.message.edit_text(
        f"{mention(call.from_user.id, call.from_user.full_name)}: {RPS[choice]}\n"
        f"Бот: {RPS[mine]}\n<b>{result}</b>")
    await call.answer()


@dp.my_chat_member()
async def added(event: ChatMemberUpdated, bot: Bot):
    old, new = event.old_chat_member.status, event.new_chat_member.status
    if event.chat.type not in ("group", "supergroup"):
        return
    if new == "administrator" and old != "administrator":
        text = "Права получил, готов к работе. Команды: /help"
        if not event.new_chat_member.can_restrict_members:
            text = "Я админ, но мне нужно право «Блокировка пользователей»."
    elif new in ("member", "restricted") and old in ("left", "kicked"):
        text = ("👋 Привет! Для работы с группой мне нужны права администратора, "
                "включая «Блокировку пользователей».")
    else:
        return
    try:
        await bot.send_message(event.chat.id, text)
    except TelegramAPIError as error:
        logging.warning("Не смог отправить приветствие: %s", error)


async def main():
    logging.basicConfig(level=logging.INFO)
    bot = Bot(TOKEN or os.environ["BOT_TOKEN"], default=DefaultBotProperties(parse_mode="HTML"))
    watcher = asyncio.create_task(guard.watch(bot))  # noqa: F841
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
